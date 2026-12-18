export function StatusBadge(props: { status: string }) {
  return <span className={`badge ${props.status.toLowerCase()}`}>{props.status}</span>;
}
