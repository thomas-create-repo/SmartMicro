import type { Dispatch, SetStateAction } from 'react';

import type { QuizContent, Scene, Stage } from '@/core/contracts';
import type { SimulationBridge } from '@/core/bridge';

import type { Grade, Learning } from '@/core/classroom/playerTypes';
import { SceneView } from './SceneView';

type PlayerControl = { current: { bridge?: SimulationBridge } };

type Props = {
  stage: Stage;
  scene: Scene;
  page: number;
  focus?: string;
  laser?: string;
  control: PlayerControl;
  quiz: QuizContent | null;
  grade?: Grade;
  answers: Record<string, string>;
  caption: string;
  error: string;
  paused: boolean;
  playing: boolean;
  step: number;
  learning?: Learning;
  navigate: (index: number, autoplay?: boolean) => boolean;
  setAnswers: Dispatch<SetStateAction<Record<string, string>>>;
  reportError: (message: string) => void;
  play: () => Promise<void>;
  resume: () => Promise<void>;
  pause: () => Promise<void>;
  submit: (skip?: boolean) => Promise<void>;
};

export function PlayerView({
  stage,
  scene,
  page,
  focus,
  laser,
  control,
  quiz,
  grade,
  answers,
  caption,
  error,
  paused,
  playing,
  step,
  learning,
  navigate,
  setAnswers,
  reportError,
  play,
  resume,
  pause,
  submit,
}: Props) {
  return (
    <div className="player">
      <div className="player-top">
        <div>
          <small>
            P{page + 1} / {stage.scenes.length}
          </small>
          <h2>{scene.title}</h2>
        </div>
        <select aria-label="跳转页面" value={page} onChange={(e) => navigate(Number(e.target.value))}>
          {stage.scenes.map((s, i) => (
            <option key={s.id} value={i}>
              {i + 1}. {s.title}
            </option>
          ))}
        </select>
      </div>
      <SceneView
        stage={stage}
        scene={scene}
        focus={focus}
        laser={laser}
        onBridge={(b) => {
          control.current.bridge = b;
        }}
        onError={(e) => reportError(e)}
      >
        {quiz &&
          quiz.questions.map((q) => (
            <section key={q.id}>
              <h3>{q.text}</h3>
              {q.options.map((o) => (
                <label key={o.id} className="choice">
                  <input
                    type="radio"
                    name={q.id}
                    value={o.id}
                    disabled={!!grade}
                    checked={answers[q.id] === o.id}
                    onChange={() => setAnswers({ ...answers, [q.id]: o.id })}
                  />
                  {o.text}
                </label>
              ))}
              {grade &&
                grade.results.find((r) => r.questionId === q.id) &&
                (() => {
                  const result = grade.results.find((r) => r.questionId === q.id)!;
                  return (
                    <div className="answer">
                      {grade.status === 'skipped' ? '已跳过' : result.correct ? '回答正确' : '回答错误'}
                      {result.answer && <p>正确选项：{q.options.find((o) => o.id === result.answer)?.text}</p>}
                      <p>{result.explanation}</p>
                    </div>
                  );
                })()}
            </section>
          ))}
      </SceneView>
      {caption && <p className="caption">{caption}</p>}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {paused && scene.type === 'interactive' && (
        <p className="notice">可以自由调整参数。继续讲解会恢复老师暂停前的演示状态。</p>
      )}
      <div className="play-controls">
        <button disabled={page === 0 || learning?.busy} onClick={() => navigate(page - 1)}>
          上一页
        </button>
        {learning?.control ? (
          <button
            className="primary"
            disabled={learning.busy || learning.control.disabled}
            onClick={learning.control.onClick}
          >
            {learning.control.label}
          </button>
        ) : !playing ? (
          <button
            className="primary"
            disabled={learning?.busy}
            onClick={() =>
              learning ? learning.onPlay(!error && step >= scene.actions.length && step > 0) : void play()
            }
          >
            {error
              ? '重试当前步骤'
              : step >= scene.actions.length && step
                ? '重新讲解'
                : step
                  ? '从当前步骤播放'
                  : '开始讲解'}
          </button>
        ) : paused ? (
          <button
            className="primary"
            disabled={learning?.busy}
            onClick={() => (learning ? learning.onPlay() : void resume())}
          >
            {scene.type === 'interactive' ? '恢复演示并继续' : '继续'}
          </button>
        ) : (
          <button disabled={learning?.busy} onClick={() => (learning ? learning.onPause() : void pause())}>
            暂停
          </button>
        )}
        {quiz && !playing && !grade && (
          <>
            <button disabled={quiz.questions.some((q) => !answers[q.id])} onClick={() => void submit()}>
              提交答案
            </button>
            <button onClick={() => void submit(true)}>跳过测验</button>
          </>
        )}
        <button disabled={page + 1 >= stage.scenes.length || learning?.busy} onClick={() => navigate(page + 1)}>
          {grade ? '继续课堂' : '下一页'}
        </button>
        {learning && (
          <button
            className="page-replay"
            title="重播当前页"
            aria-label="重播当前页"
            disabled={learning.busy}
            onClick={() => learning.onPlay(true)}
          >
            ↻
          </button>
        )}
        <span className="muted">
          讲解步骤 {step} / {scene.actions.length}
        </span>
      </div>
      {!!scene.sourceIds.length && (
        <details>
          <summary>本页参考资料</summary>
          {stage.sources
            .filter((s) => scene.sourceIds.includes(s.id))
            .map((s) => (
              <p key={s.id}>
                <a href={s.url} target="_blank" rel="noreferrer">
                  {s.title}
                </a>
              </p>
            ))}
        </details>
      )}
    </div>
  );
}
