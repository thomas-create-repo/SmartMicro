import { useEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import type { Element, Scene, Stage } from '@/core/contracts';
import { simulationDocument, type SimulationBridge, type Reply } from '@/core/bridge';
import { VisualElement } from '@/components/classroom/SlideElements';

export function Slide({ stage, scene, focus, laser }: { stage: Stage; scene: Scene; focus?: string; laser?: string }) {
  const container = useRef<HTMLDivElement>(null),
    [width, setWidth] = useState(1280);
  const [zoom, setZoom] = useState(false);
  useEffect(() => {
    const observer = new ResizeObserver((entries) => setWidth(entries[0].contentRect.width));
    if (container.current) observer.observe(container.current);
    return () => observer.disconnect();
  }, []);
  if (scene.content.type !== 'slide') return null;
  const content = scene.content,
    scale = zoom ? 1 : Math.min(1, width / content.width),
    target = content.elements.find((e) => e.id === focus),
    pointer = content.elements.find((e) => e.id === laser);
  return (
    <div className="slide-shell" ref={container}>
      <button className="zoom" onClick={() => setZoom(!zoom)} aria-label="放大幻灯片">
        {zoom ? '适应窗口' : '放大查看'}
      </button>
      <div className="slide-scroll">
        <div style={{ width: content.width * scale, height: content.height * scale, position: 'relative' }}>
          <div
            data-canvas
            style={{
              width: content.width,
              height: content.height,
              position: 'absolute',
              transform: `scale(${scale})`,
              transformOrigin: 'top left',
              background: stage.theme.background,
              color: stage.theme.foreground,
              fontFamily: stage.theme.fontFamily,
            }}
          >
            {content.elements.map((e) => (
              <VisualElement key={e.id} element={e} />
            ))}
            {target && (
              <div
                className="spotlight"
                style={{ left: target.x - 8, top: target.y - 8, width: target.width + 16, height: target.height + 16 }}
              />
            )}
            {pointer && (
              <div
                className="laser"
                style={{ left: pointer.x + pointer.width / 2, top: pointer.y + pointer.height / 2 }}
              />
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
export function Simulation({
  scene,
  onBridge,
  onError,
}: {
  scene: Scene;
  onBridge: (bridge: SimulationBridge) => void;
  onError: (error: string) => void;
}) {
  const iframe = useRef<HTMLIFrameElement>(null);
  const simulationKey = JSON.stringify(scene.content);
  const instance = useMemo(() => crypto.randomUUID(), [scene.id, simulationKey]);
  const pending = useRef(
    new Map<
      string,
      { resolve: (v: Reply) => void; reject: (e: Error) => void; timer: ReturnType<typeof setTimeout> }
    >(),
  );
  const [ready, setReady] = useState(false);
  const document = useMemo(() => simulationDocument(scene, instance), [simulationKey, scene.id, instance]);
  const callbacks = useRef({ onBridge, onError });
  callbacks.current = { onBridge, onError };
  useEffect(() => {
    setReady(false);
    let live = true;
    const request: SimulationBridge['request'] = (type, payload = {}) =>
      new Promise((resolve, reject) => {
        const requestId = crypto.randomUUID(),
          timer = setTimeout(() => {
            pending.current.delete(requestId);
            reject(Error('实验反馈超时'));
          }, 5000);
        pending.current.set(requestId, { resolve, reject, timer });
        iframe.current?.contentWindow?.postMessage(
          { channel: 'openmaic', sceneId: scene.id, instanceId: instance, requestId, type, payload },
          '*',
        );
      });
    const timeout = setTimeout(() => callbacks.current.onError('实验未能在限定时间就绪'), 7000);
    const receive = (event: MessageEvent) => {
      const m = event.data;
      if (
        !live ||
        event.source !== iframe.current?.contentWindow ||
        !m ||
        m.channel !== 'openmaic' ||
        m.sceneId !== scene.id ||
        m.instanceId !== instance
      )
        return;
      if (m.type === 'READY') {
        clearTimeout(timeout);
        setReady(true);
        callbacks.current.onBridge({ request, instanceId: instance });
      } else if (m.type === 'ACK' || m.type === 'ERROR') {
        const waiter = pending.current.get(m.requestId);
        if (waiter) {
          clearTimeout(waiter.timer);
          pending.current.delete(m.requestId);
          m.type === 'ACK' ? waiter.resolve(m) : waiter.reject(Error(m.error));
        } else if (!m.requestId && m.type === 'ERROR') callbacks.current.onError(m.error);
      }
    };
    window.addEventListener('message', receive);
    return () => {
      live = false;
      clearTimeout(timeout);
      window.removeEventListener('message', receive);
      for (const p of pending.current.values()) {
        clearTimeout(p.timer);
        p.reject(Error('实验实例已切换'));
      }
      pending.current.clear();
    };
  }, [scene.id, instance]);
  return (
    <div data-simulation-ready={ready}>
      <iframe
        title={scene.title}
        ref={iframe}
        sandbox="allow-scripts"
        referrerPolicy="no-referrer"
        srcDoc={document}
        className="simulation"
      />
    </div>
  );
}
export function SceneView({
  stage,
  scene,
  focus,
  laser,
  onBridge,
  onError,
  children,
}: {
  stage: Stage;
  scene: Scene;
  focus?: string;
  laser?: string;
  onBridge: (b: SimulationBridge) => void;
  onError: (e: string) => void;
  children?: React.ReactNode;
}) {
  return scene.type === 'slide' ? (
    <Slide {...{ stage, scene, focus, laser }} />
  ) : scene.type === 'interactive' ? (
    <Simulation {...{ scene, onBridge, onError }} />
  ) : (
    <div className="quiz-sheet">
      <h2>{scene.title}</h2>
      {children ||
        (scene.content.type === 'quiz' &&
          scene.content.questions.map((q) => (
            <section key={q.id}>
              <h3>{q.text}</h3>
              {q.options.map((o) => (
                <p key={o.id}>
                  {o.id}. {o.text}
                </p>
              ))}
            </section>
          )))}
    </div>
  );
}
