import { useEffect, useRef, type CSSProperties } from 'react';
import katex from 'katex';

import type { Element } from '@/core/contracts';

function Chart({ element: e }: { element: Element }) {
  const points = e.points || [],
    max = Math.max(1, ...points.map((p) => p.y)),
    min = Math.min(0, ...points.map((p) => p.y));
  const xMin = Math.min(...points.map((p) => p.x)),
    xMax = Math.max(xMin + 1, ...points.map((p) => p.x));
  const py = (v: number) => 160 - ((v - min) / (max - min)) * 130,
    px = (v: number) => 40 + ((v - xMin) / (xMax - xMin)) * 230;
  return (
    <svg
      viewBox="0 0 320 200"
      width="100%"
      height="100%"
      style={{ display: 'block' }}
      role="img"
      aria-label={`${e.xLabel}与${e.yLabel}图表`}
    >
      <path d="M40 25 V160 H295" fill="none" stroke={e.color} />
      {e.chartType === 'bar' ? (
        points.map((p, i) => (
          <g key={i}>
            <rect
              x={45 + (i * 245) / points.length}
              y={Math.min(py(p.y), py(0))}
              width={180 / points.length}
              height={Math.abs(py(p.y) - py(0))}
              fill={e.stroke}
            />
            <text x={45 + (i * 245) / points.length} y={180} fontSize={11}>
              {p.label || p.x}
            </text>
            <text x={45 + (i * 245) / points.length} y={py(p.y) - 5} fontSize={11}>
              {p.y}
            </text>
          </g>
        ))
      ) : (
        <>
          {e.chartType === 'line' && (
            <polyline
              points={points.map((p) => `${px(p.x)},${py(p.y)}`).join(' ')}
              fill="none"
              stroke={e.stroke}
              strokeWidth="3"
            />
          )}
          {points.map((p, i) => (
            <g key={i}>
              <circle cx={px(p.x)} cy={py(p.y)} r={5} fill={e.stroke} />
              <text x={px(p.x) + 7} y={py(p.y) - 6} fontSize={11}>
                {p.label || p.y}
              </text>
            </g>
          ))}
        </>
      )}
      <text x={310} y={198} textAnchor="end" fontSize={12}>
        {e.xLabel}
      </text>
      <text x={8} y={18} fontSize={12}>
        {e.yLabel}
      </text>
    </svg>
  );
}
function Formula({ text }: { text: string }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    try {
      katex.render(text, ref.current!, { throwOnError: true, displayMode: true, trust: false });
    } catch (error) {
      if (ref.current) {
        ref.current.textContent = String(error);
        ref.current.dataset.renderError = 'formula';
      }
    }
  }, [text]);
  return <div ref={ref} />;
}
export function VisualElement({ element: e }: { element: Element }) {
  const style: CSSProperties = {
    position: 'absolute',
    left: e.x,
    top: e.y,
    width: e.width,
    height: e.height,
    color: e.color,
    background: e.type === 'shape' ? 'transparent' : e.background,
    fontSize: e.fontSize,
    fontWeight: e.fontWeight,
    textAlign: e.align,
    opacity: e.opacity,
    transform: `rotate(${e.rotation}deg)`,
    borderRadius: e.radius,
    boxSizing: 'border-box',
  };
  let body;
  if (e.type === 'image')
    body = (
      <img
        src={`/api/media/${e.mediaId}`}
        alt={e.alt || e.text}
        style={{ display: 'block', width: '100%', height: '100%', objectFit: 'contain' }}
      />
    );
  else if (e.type === 'formula') body = <Formula text={e.text} />;
  else if (e.type === 'chart') body = <Chart element={e} />;
  else if (e.type === 'table')
    body = (
      <table style={{ fontSize: e.fontSize, width: '100%', height: '100%', borderCollapse: 'collapse' }}>
        <tbody>
          {e.rows.map((r, i) => (
            <tr key={i}>
              {r.map((v, j) => (
                <td key={j} style={{ padding: 8, border: `1px solid ${e.stroke}` }}>
                  {v}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    );
  else if (e.type === 'shape')
    body = (
      <svg width="100%" height="100%" style={{ display: 'block' }} viewBox={`0 0 ${e.width} ${e.height}`}>
        {e.shape === 'ellipse' ? (
          <ellipse
            cx={e.width / 2}
            cy={e.height / 2}
            rx={Math.max(1, e.width / 2 - e.strokeWidth)}
            ry={Math.max(1, e.height / 2 - e.strokeWidth)}
            fill={e.background}
            stroke={e.stroke}
            strokeWidth={e.strokeWidth}
          />
        ) : e.shape === 'arrow' ? (
          <path
            d={`M0 ${e.height * 0.25} H${e.width * 0.65} V0 L${e.width} ${e.height / 2} L${e.width * 0.65} ${e.height} V${e.height * 0.75} H0Z`}
            fill={e.background}
            stroke={e.stroke}
            strokeWidth={e.strokeWidth}
          />
        ) : (
          <rect
            x={e.strokeWidth / 2}
            y={e.strokeWidth / 2}
            width={Math.max(1, e.width - e.strokeWidth)}
            height={Math.max(1, e.height - e.strokeWidth)}
            rx={e.radius}
            fill={e.background}
            stroke={e.stroke}
            strokeWidth={e.strokeWidth}
          />
        )}
      </svg>
    );
  else if (e.type === 'line')
    body = (
      <svg width="100%" height="100%" style={{ display: 'block' }}>
        <line x1="0" y1="0" x2="100%" y2="100%" stroke={e.stroke} strokeWidth={e.strokeWidth} />
      </svg>
    );
  else body = <div style={{ whiteSpace: 'pre-wrap', lineHeight: 1.35, width: '100%', height: '100%' }}>{e.text}</div>;
  return (
    <div data-element-id={e.id} data-element-type={e.type} style={style}>
      {body}
    </div>
  );
}
