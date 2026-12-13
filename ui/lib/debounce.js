/** Hoãn gọi fn đến khi hết `ms` mà không có lần gọi mới. Có .cancel() và .flush(). */
export function debounce(fn, ms) {
  let t = null, args = null;
  const d = (...a) => { args = a; clearTimeout(t); t = setTimeout(() => { t = null; fn(...args); }, ms); };
  d.cancel = () => { clearTimeout(t); t = null; };
  d.flush = () => { if (t !== null) { clearTimeout(t); t = null; fn(...args); } };
  return d;
}
