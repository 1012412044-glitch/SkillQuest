function EmptyState({
  eyebrow = "NO DATA YET",
  title,
  description,
  actionLabel,
  onAction,
}) {
  return (
    <section className="empty-state" aria-live="polite">
      <span className="eyebrow">{eyebrow}</span>
      <h2>{title}</h2>
      <p>{description}</p>
      {actionLabel && onAction && (
        <button className="outline-btn" type="button" onClick={onAction}>
          {actionLabel}
        </button>
      )}
    </section>
  );
}

export default EmptyState;