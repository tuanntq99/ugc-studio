/** Xem trước ảnh qua Api.image_data (UI không đọc được đường dẫn đĩa). Có bộ nhớ đệm theo root+rel. */
const cache = new Map();

export async function loadImage(api, rel, root = "tmp") {
  const key = `${root}:${rel}`;
  if (cache.has(key)) return cache.get(key);
  const r = await api.image_data(rel, root);
  if (r && !r.error && r.data_url) cache.set(key, r);
  return r;
}

export function clearImageCache() { cache.clear(); }
