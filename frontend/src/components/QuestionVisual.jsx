import React from "react";

function labelOf(value) {
  if (value === null || value === undefined) return "";
  if (["string", "number", "boolean"].includes(typeof value)) return String(value);
  if (typeof value === "object") {
    return String(value.label ?? value.name ?? value.value ?? value.id ?? "");
  }
  return "";
}

function firstArray(data, keys) {
  return keys.map((key) => data?.[key]).find(Array.isArray) || [];
}

function QuestionVisual({ type, data = {} }) {
  if (!type || type === "none" || !data || typeof data !== "object") return null;

  const cells = firstArray(data, ["values", "items", "elements", "nodes", "steps", "sequence"]);
  const rows = Array.isArray(data.rows) ? data.rows : [];
  const headers = Array.isArray(data.headers) ? data.headers : [];
  const points = firstArray(data, ["items", "points", "series", "processes", "tasks"]);
  let content = null;

  if (type === "table" && rows.length) {
    content = (
      <div className="question-visual-table-wrap"><table className="question-visual-table">
        {headers.length > 0 && <thead><tr>{headers.map((header, index) => <th key={index}>{labelOf(header)}</th>)}</tr></thead>}
        <tbody>{rows.map((row, rowIndex) => (
          <tr key={rowIndex}>{(Array.isArray(row) ? row : Object.values(row || {})).map((value, columnIndex) => <td key={columnIndex}>{labelOf(value)}</td>)}</tr>
        ))}</tbody>
      </table></div>
    );
  } else if (type === "chart" && points.length && points.every((point) => Number.isFinite(Number(point?.value ?? point?.count)))) {
    const maximum = Math.max(1, ...points.map((point) => Number(point.value ?? point.count)));
    content = <div className="question-visual-bars" role="img" aria-label="Saved question chart">
      {points.map((point, index) => {
        const value = Number(point.value ?? point.count);
        return <div className="question-visual-bar-row" key={index}>
          <span>{labelOf(point)}</span><span className="question-visual-bar-track"><i style={{ width: `${Math.max(2, (value / maximum) * 100)}%` }} /></span><b>{value}</b>
        </div>;
      })}
    </div>;
  } else if (["data_structure", "memory_blocks"].includes(type) && cells.length) {
    const pointers = ["head", "tail", "top", "front", "rear"].filter((key) => data[key] !== undefined);
    content = <>
      {pointers.length > 0 && <div className="question-visual-pointers">{pointers.map((key) => <span key={key}><b>{key}</b>: {labelOf(data[key])}</span>)}</div>}
      <div className="question-visual-cells" role="list" aria-label="Saved data structure state">
        {cells.map((cell, index) => <div className="question-visual-cell" role="listitem" key={index}>
          {labelOf(cell)}{Array.isArray(data.edges) && index < cells.length - 1 && <span className="question-visual-arrow" aria-hidden="true">→</span>}
        </div>)}
      </div>
      {Array.isArray(data.edges) && data.edges.length > 0 && <ul className="question-visual-edges">{data.edges.map((edge, index) => <li key={index}>{labelOf(edge.from)} → {labelOf(edge.to)}{edge.label ? ` · ${labelOf(edge.label)}` : ""}</li>)}</ul>}
    </>;
  } else if (type === "diagram" && cells.length) {
    content = <ol className="question-visual-steps">{cells.map((item, index) => <li key={index}>{labelOf(item)}</li>)}</ol>;
  } else if (type === "gantt" && points.length) {
    content = <div className="question-visual-gantt">{points.map((item, index) => <div key={index}><b>{labelOf(item)}</b><span>{item.start ?? item.from ?? ""} → {item.end ?? item.to ?? ""}</span></div>)}</div>;
  }

  if (!content) return null;
  return <figure className={`question-visual question-visual-${type}`}>
    <figcaption>{data.title ? labelOf(data.title) : "Question visual"}</figcaption>
    {content}
    {data.caption && <small>{labelOf(data.caption)}</small>}
  </figure>;
}

export default QuestionVisual;
