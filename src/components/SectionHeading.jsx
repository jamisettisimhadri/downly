export default function SectionHeading({ eyebrow, title, description, align = 'center', id }) {
  return (
    <div className={`section-heading section-heading--${align}`} id={id}>
      {eyebrow && <span className="eyebrow">{eyebrow}</span>}
      <h2>{title}</h2>
      {description && <p>{description}</p>}
    </div>
  );
}
