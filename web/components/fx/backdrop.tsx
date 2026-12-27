/** The still layer behind every page: a drawing grid and two slow lights. CSS only. */
export function Backdrop() {
  return (
    <div aria-hidden className="pointer-events-none fixed inset-0 -z-10 overflow-hidden">
      <div className="backdrop-light absolute -left-[15%] -top-[30%] h-[80vh] w-[80vw]" />
      <div className="backdrop-light-2 absolute -right-[20%] top-[25%] h-[90vh] w-[70vw]" />
      <div className="backdrop-grid absolute inset-0" />
    </div>
  );
}
