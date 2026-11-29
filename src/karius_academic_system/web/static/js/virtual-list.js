// KAS v2.0.0 — Cuộn ảo (virtual scrolling) cho Duyệt Kho & Tìm kiếm. ES module thuần, không cần bundler (100% ngoại tuyến).
// Chỉ vẽ các dòng đang nhìn thấy (+ vùng đệm); hai dòng đệm (spacer) giữ đúng chiều cao thanh cuộn cho hàng chục nghìn mục.

/**
 * Tính cửa sổ dòng cần vẽ. Hàm thuần — được kiểm thử trực tiếp bằng Node.
 * @returns {{start:number,end:number,padTop:number,padBottom:number}}
 */
export function computeWindow({ scrollTop, viewportHeight, rowHeight, total, overscan = 8 }) {
  if (!(total > 0) || !(rowHeight > 0)) return { start: 0, end: 0, padTop: 0, padBottom: 0 };
  const maxTop = Math.max(0, total * rowHeight - viewportHeight);
  const top = Math.min(Math.max(0, scrollTop), maxTop);
  const first = Math.floor(top / rowHeight);
  const visible = Math.ceil(viewportHeight / rowHeight) + 1;
  const start = Math.max(0, first - overscan);
  const end = Math.min(total, first + visible + overscan);
  return { start, end, padTop: start * rowHeight, padBottom: Math.max(0, (total - end) * rowHeight) };
}

/**
 * Gắn cuộn ảo cho một bảng.
 * @param {{wrap:HTMLElement, tbody:HTMLElement, items:any[], renderRow:(item:any,idx:number)=>string, colSpan:number,
 *          rowHeight?:number, overscan?:number}} opts
 */
export function mountVirtualTable(opts) {
  const { wrap, tbody, renderRow, colSpan, overscan = 8 } = opts;
  let items = opts.items || [];
  let rowHeight = opts.rowHeight || 0;
  let raf = 0;
  let destroyed = false;

  const spacer = (h, cls) => (h > 0 ? `<tr class="vspacer ${cls}" aria-hidden="true"><td colspan="${colSpan}" style="height:${h}px;padding:0;border:0"></td></tr>` : '');

  function render() {
    raf = 0;
    if (destroyed) return;
    if (!rowHeight) {
      // Đo chiều cao dòng thật từ vài dòng đầu (các dòng đồng nhất vì nội dung không xuống hàng).
      tbody.innerHTML = items.slice(0, 12).map(renderRow).join('');
      const first = tbody.querySelector('tr');
      rowHeight = (first && first.offsetHeight) || 46;
    }
    const w = computeWindow({ scrollTop: wrap.scrollTop, viewportHeight: wrap.clientHeight || 600, rowHeight, total: items.length, overscan });
    let html = spacer(w.padTop, 'top');
    for (let i = w.start; i < w.end; i++) html += renderRow(items[i], i);
    html += spacer(w.padBottom, 'bottom');
    tbody.innerHTML = html;
  }

  const schedule = () => { if (!raf && !destroyed) raf = requestAnimationFrame(render); };
  wrap.addEventListener('scroll', schedule, { passive: true });
  window.addEventListener('resize', schedule);
  render();

  return {
    get rowHeight() { return rowHeight; },
    refresh: render,
    update(next) { items = next || []; wrap.scrollTop = 0; render(); },
    scrollToIndex(idx) {
      const y = idx * rowHeight;
      const vh = wrap.clientHeight || 600;
      if (y < wrap.scrollTop) wrap.scrollTop = y;
      else if (y + rowHeight > wrap.scrollTop + vh) wrap.scrollTop = y + rowHeight - vh;
      render();
    },
    destroy() {
      destroyed = true;
      if (raf) cancelAnimationFrame(raf);
      wrap.removeEventListener('scroll', schedule);
      window.removeEventListener('resize', schedule);
    },
  };
}

/** Dành cho lưới (grid): hiển thị dần theo lô để không dựng hàng nghìn ô cùng lúc. */
export function chunkedSlice(items, shown, step = 600) {
  const end = Math.min(items.length, Math.max(step, shown));
  return { visible: items.slice(0, end), end, remaining: items.length - end, nextShown: Math.min(items.length, end + step) };
}
