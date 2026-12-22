export function Unreachable() {
  return (
    <p className="alert" role="alert">
      The dashboard can't reach the backend. Start it with{" "}
      <code>npm run dev</code>, and this page will update on its own.
    </p>
  );
}
