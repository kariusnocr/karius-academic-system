// KAS v2.6.0 — Second Brain & Mạng lưới Liên kết Tri thức kiểu Obsidian (Knowledge Graph Studio)
// 100% thuần Vanilla ES Module + HTML5 Canvas 2D — Không phụ thuộc CDN ngoài, chạy mượt trên Windows & Android.

const esc = (s) =>
  String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const NOTE_TYPE_LABELS = {
  permanent: 'Vĩnh viễn',
  literature: 'Tài liệu',
  fleeting: 'Nhanh',
  moc: 'MOC',
  daily: 'Nhật ký',
  concept: 'Khái niệm',
  document: 'Tệp kho',
  unresolved: 'Chưa tạo',
  tag: 'Thẻ',
};

const RELATION_LABELS = {
  wikilink: 'Wikilink',
  embed: 'Nhúng',
  references: 'Tham khảo',
  supports: 'Ủng hộ',
  contradicts: 'Phản biện',
  extends: 'Mở rộng',
  part_of: 'Thuộc MOC',
  annotates: 'Chú thích',
  cites: 'Trích dẫn',
  related: 'Liên quan',
  tagged: 'Gắn thẻ',
  semantic: 'Gợi ý AI',
};

const RELATION_COLORS = {
  supports: '#10b981',
  contradicts: '#ef4444',
  extends: '#0ea5e9',
  part_of: '#f59e0b',
  annotates: '#14b8a6',
  references: '#38bdf8',
  cites: '#06b6d4',
  embed: '#22c55e',
  semantic: '#f59e0b',
  tagged: '#64748b',
  wikilink: '#64748b',
  related: '#94a3b8',
};

const COMMUNITY_PALETTE = [
  '#0ea5e9',
  '#10b981',
  '#f59e0b',
  '#14b8a6',
  '#f97316',
  '#06b6d4',
  '#84cc16',
  '#e11d48',
  '#0284c7',
  '#d97706',
];

function toast(msg, type = 'info') {
  if (typeof globalThis.showToast === 'function') globalThis.showToast(msg, type);
}

async function api(url, opts) {
  if (typeof globalThis.apiFetch === 'function') return globalThis.apiFetch(url, opts);
  const r = await fetch(url, opts);
  const data = await r.json().catch(() => ({}));
  return { ok: r.ok, status: r.status, data };
}

function getThemeColors() {
  const isLight = document.documentElement.getAttribute('data-theme') === 'light';
  return isLight
    ? {
        bg: '#f6f5f1',
        grid: 'rgba(15, 23, 42, 0.045)',
        label: '#14181f',
        labelMuted: '#5c6675',
        edgeBase: 'rgba(15, 23, 42, 0.22)',
        ring: '#ffffff',
        highlightRing: '#0284c7',
        ghostStroke: '#64748b',
        pathColor: '#d97706',
      }
    : {
        bg: '#090c11',
        grid: 'rgba(255, 255, 255, 0.035)',
        label: '#f3f4f6',
        labelMuted: '#8b95a5',
        edgeBase: 'rgba(148, 163, 184, 0.28)',
        ring: '#0c0e12',
        highlightRing: '#38bdf8',
        ghostStroke: '#94a3b8',
        pathColor: '#f59e0b',
      };
}

function nodeBaseColor(node, colorMode) {
  if (node.kind === 'unresolved') return '#94a3b8';
  if (node.kind === 'tag') return '#14b8a6';
  if (colorMode === 'community') {
    return COMMUNITY_PALETTE[Math.abs(Number(node.community || 0)) % COMMUNITY_PALETTE.length];
  }
  if (node.kind === 'doc') return '#10b981';
  switch (node.note_type) {
    case 'moc':
      return '#f59e0b';
    case 'literature':
      return '#14b8a6';
    case 'daily':
      return '#f97316';
    case 'fleeting':
      return '#38bdf8';
    case 'concept':
      return '#06b6d4';
    default:
      return '#0ea5e9';
  }
}

// ============================================================================
// 1. ĐỘNG CƠ ĐỒ THỊ LỰC HTML5 CANVAS 2D (60FPS, PAN/ZOOM/DRAG/SPOTLIGHT)
// ============================================================================
class ForceGraphCanvas {
  constructor(canvas, opts = {}) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.mini = Boolean(opts.mini);
    this.onSelect = opts.onSelect || (() => {});
    this.onDoubleClick = opts.onDoubleClick || (() => {});
    this.onHoverChange = opts.onHoverChange || (() => {});

    this.nodes = [];
    this.nodeMap = new Map();
    this.edges = [];
    this.adj = new Map();
    this.selectedId = '';
    this.hoverId = '';
    this.pathNodeIds = new Set();
    this.pathEdgeKeys = new Set();

    this.colorMode = 'type'; // 'type' | 'community'
    this.showLabels = true;
    this.repulsion = this.mini ? 1600 : 3600;
    this.linkDist = this.mini ? 74 : 112;
    this.physicsRunning = true;
    this.alpha = 0;

    this.cam = { x: 0, y: 0, zoom: 1 };
    this._dragNode = null;
    this._panning = false;
    this._panStart = { x: 0, y: 0, camX: 0, camY: 0 };
    this._moved = false;
    this._raf = 0;
    this._dpr = Math.min(2, window.devicePixelRatio || 1);

    this._bindEvents();
    this.resize();
  }

  resize() {
    if (!this.canvas || !this.canvas.parentElement) return;
    const rect = this.canvas.parentElement.getBoundingClientRect();
    const w = Math.max(160, Math.floor(rect.width));
    const h = Math.max(140, Math.floor(rect.height));
    this._dpr = Math.min(2, window.devicePixelRatio || 1);
    if (this.canvas.width !== Math.floor(w * this._dpr) || this.canvas.height !== Math.floor(h * this._dpr)) {
      this.canvas.width = Math.floor(w * this._dpr);
      this.canvas.height = Math.floor(h * this._dpr);
      this.canvas.style.width = w + 'px';
      this.canvas.style.height = h + 'px';
    }
    this.w = w;
    this.h = h;
    this.render();
  }

  setData(nodes, edges, opts = {}) {
    const prevPos = new Map();
    for (const n of this.nodes) prevPos.set(n.id, { x: n.x, y: n.y, fx: n.fx, fy: n.fy });

    this.nodes = (nodes || []).map((raw) => {
      const old = prevPos.get(raw.id);
      const radius = this._computeRadius(raw);
      return {
        ...raw,
        x: old ? old.x : Number(raw.x || 0),
        y: old ? old.y : Number(raw.y || 0),
        vx: 0,
        vy: 0,
        fx: old ? old.fx : null,
        fy: old ? old.fy : null,
        radius,
      };
    });
    this.nodeMap = new Map(this.nodes.map((n) => [n.id, n]));
    this.edges = (edges || [])
      .map((e) => ({
        ...e,
        srcNode: this.nodeMap.get(e.source),
        dstNode: this.nodeMap.get(e.target),
      }))
      .filter((e) => e.srcNode && e.dstNode);

    this.adj = new Map();
    for (const n of this.nodes) this.adj.set(n.id, new Set());
    for (const e of this.edges) {
      this.adj.get(e.source)?.add(e.target);
      this.adj.get(e.target)?.add(e.source);
    }

    if (opts.selectedId !== undefined) this.selectedId = opts.selectedId;
    this.alpha = 1.0;
    this.startLoop();
    if (opts.fit !== false) {
      setTimeout(() => this.fitView(), 180);
    }
  }

  setPathHighlight(nodeIds, edges) {
    this.pathNodeIds = new Set(nodeIds || []);
    this.pathEdgeKeys = new Set();
    for (const e of edges || []) {
      this.pathEdgeKeys.add(`${e.source}=>${e.target}`);
      this.pathEdgeKeys.add(`${e.target}=>${e.source}`);
    }
    this.render();
  }

  clearPathHighlight() {
    this.pathNodeIds.clear();
    this.pathEdgeKeys.clear();
    this.render();
  }

  _computeRadius(n) {
    const deg = Number(n.degree || 0);
    const pr = Number(n.pagerank || 0);
    const base = this.mini ? 6 : 7.5;
    if (n.kind === 'tag') return Math.max(5.5, base - 1);
    if (n.kind === 'unresolved') return Math.max(6, base - 0.5);
    const bonus = Math.min(this.mini ? 7 : 13, Math.sqrt(deg) * 2.4 + pr * 4.5);
    return base + bonus + (n.note_type === 'moc' ? 2.5 : 0) + (n.is_center ? 2 : 0);
  }

  screenToWorld(sx, sy) {
    return {
      x: (sx - this.w / 2) / this.cam.zoom + this.cam.x,
      y: (sy - this.h / 2) / this.cam.zoom + this.cam.y,
    };
  }

  worldToScreen(wx, wy) {
    return {
      x: (wx - this.cam.x) * this.cam.zoom + this.w / 2,
      y: (wy - this.cam.y) * this.cam.zoom + this.h / 2,
    };
  }

  hitTest(sx, sy) {
    const w = this.screenToWorld(sx, sy);
    for (let i = this.nodes.length - 1; i >= 0; i--) {
      const n = this.nodes[i];
      const dx = w.x - n.x;
      const dy = w.y - n.y;
      const hitR = Math.max(n.radius + 5, 11 / Math.max(0.5, this.cam.zoom));
      if (dx * dx + dy * dy <= hitR * hitR) return n;
    }
    return null;
  }

  fitView() {
    if (!this.nodes.length) {
      this.cam = { x: 0, y: 0, zoom: 1 };
      this.render();
      return;
    }
    let minX = Infinity,
      maxX = -Infinity,
      minY = Infinity,
      maxY = -Infinity;
    for (const n of this.nodes) {
      if (n.x < minX) minX = n.x;
      if (n.x > maxX) maxX = n.x;
      if (n.y < minY) minY = n.y;
      if (n.y > maxY) maxY = n.y;
    }
    const pad = this.mini ? 42 : 76;
    const spanX = Math.max(80, maxX - minX + pad * 2);
    const spanY = Math.max(80, maxY - minY + pad * 2);
    const z = Math.min(2.0, Math.max(0.22, Math.min(this.w / spanX, this.h / spanY)));
    this.cam.x = (minX + maxX) / 2;
    this.cam.y = (minY + maxY) / 2;
    this.cam.zoom = z;
    this.render();
  }

  zoomBy(factor, pivotX = null, pivotY = null) {
    const sx = pivotX === null ? this.w / 2 : pivotX;
    const sy = pivotY === null ? this.h / 2 : pivotY;
    const before = this.screenToWorld(sx, sy);
    this.cam.zoom = Math.min(3.5, Math.max(0.18, this.cam.zoom * factor));
    const after = this.screenToWorld(sx, sy);
    this.cam.x += before.x - after.x;
    this.cam.y += before.y - after.y;
    this.render();
  }

  startLoop() {
    if (this._raf) return;
    const tick = () => {
      if (this.physicsRunning && this.alpha > 0.008 && this.nodes.length > 0) {
        this._stepPhysics();
        this.alpha *= 0.986;
        this.render();
        this._raf = requestAnimationFrame(tick);
      } else {
        this._raf = 0;
        this.render();
      }
    };
    this._raf = requestAnimationFrame(tick);
  }

  reheat(a = 0.65) {
    this.alpha = Math.max(this.alpha, a);
    this.startLoop();
  }

  _stepPhysics() {
    const nodes = this.nodes;
    const nLen = nodes.length;
    const rep = this.repulsion;
    const kDist = this.linkDist;
    const gravity = this.mini ? 0.045 : 0.022;
    const step = Math.min(1, 0.35 + this.alpha * 0.65);

    // 1. Đẩy Coulomb giữa các cặp nút (giới hạn bán kính hiệu lực khi đồ thị lớn)
    const maxDistSq = nLen > 180 ? 220000 : 900000;
    for (let i = 0; i < nLen; i++) {
      const a = nodes[i];
      for (let j = i + 1; j < nLen; j++) {
        const b = nodes[j];
        let dx = b.x - a.x;
        let dy = b.y - a.y;
        let d2 = dx * dx + dy * dy;
        if (d2 > maxDistSq) continue;
        if (d2 < 9) {
          dx = (Math.sin(i * 12.98 + j) || 0.5) * 3;
          dy = (Math.cos(j * 78.23 + i) || 0.5) * 3;
          d2 = dx * dx + dy * dy;
        }
        const d = Math.sqrt(d2);
        const f = (rep / d2) * step;
        const fx = (dx / d) * f;
        const fy = (dy / d) * f;
        a.vx -= fx;
        a.vy -= fy;
        b.vx += fx;
        b.vy += fy;
      }
    }

    // 2. Lò xo hút Hooke theo cạnh
    for (const e of this.edges) {
      const a = e.srcNode;
      const b = e.dstNode;
      const dx = b.x - a.x;
      const dy = b.y - a.y;
      const d = Math.sqrt(dx * dx + dy * dy) || 1;
      const target = e.is_semantic ? kDist * 1.35 : kDist;
      const k = (e.is_semantic ? 0.015 : 0.048) * step;
      const force = (d - target) * k;
      const fx = (dx / d) * force;
      const fy = (dy / d) * force;
      a.vx += fx;
      a.vy += fy;
      b.vx -= fx;
      b.vy -= fy;
    }

    // 3. Hút tâm + Giảm chấn vận tốc
    for (const n of nodes) {
      if (n.fx !== null && n.fx !== undefined) {
        n.x = n.fx;
        n.y = n.fy;
        n.vx = 0;
        n.vy = 0;
        continue;
      }
      n.vx -= n.x * gravity * step;
      n.vy -= n.y * gravity * step;
      n.vx *= 0.82;
      n.vy *= 0.82;
      const maxV = 22;
      const spd = Math.sqrt(n.vx * n.vx + n.vy * n.vy);
      if (spd > maxV) {
        n.vx = (n.vx / spd) * maxV;
        n.vy = (n.vy / spd) * maxV;
      }
      n.x += n.vx;
      n.y += n.vy;
    }
  }

  render() {
    const ctx = this.ctx;
    if (!ctx || !this.w || !this.h) return;
    const th = getThemeColors();
    ctx.save();
    ctx.scale(this._dpr, this._dpr);

    // Nền + lưới chấm tinh tế kiểu canvas học thuật
    ctx.fillStyle = th.bg;
    ctx.fillRect(0, 0, this.w, this.h);

    if (!this.mini) {
      const gridStep = 40 * this.cam.zoom;
      if (gridStep >= 14) {
        ctx.fillStyle = th.grid;
        const offX = ((-this.cam.x * this.cam.zoom + this.w / 2) % gridStep + gridStep) % gridStep;
        const offY = ((-this.cam.y * this.cam.zoom + this.h / 2) % gridStep + gridStep) % gridStep;
        for (let gx = offX; gx < this.w; gx += gridStep) {
          for (let gy = offY; gy < this.h; gy += gridStep) {
            ctx.fillRect(gx, gy, 1.5, 1.5);
          }
        }
      }
    }

    if (!this.nodes.length) {
      ctx.fillStyle = th.labelMuted;
      ctx.font = '13px var(--font-sans, sans-serif)';
      ctx.textAlign = 'center';
      ctx.fillText('Chưa có nút nào khớp bộ lọc. Hãy tạo ghi chú mới hoặc nhấn "Đồng bộ Đồ thị".', this.w / 2, this.h / 2);
      ctx.restore();
      return;
    }

    const focusId = this.hoverId || '';
    const focusNbrs = focusId ? this.adj.get(focusId) || new Set() : null;
    const hasPath = this.pathNodeIds.size > 0;

    ctx.save();
    ctx.translate(this.w / 2, this.h / 2);
    ctx.scale(this.cam.zoom, this.cam.zoom);
    ctx.translate(-this.cam.x, -this.cam.y);

    // 1. Vẽ các cạnh
    for (const e of this.edges) {
      const a = e.srcNode;
      const b = e.dstNode;
      const isFocusEdge = focusId && (e.source === focusId || e.target === focusId);
      const isPathEdge = hasPath && this.pathEdgeKeys.has(`${e.source}=>${e.target}`);
      let alpha = 0.62;
      if (hasPath) alpha = isPathEdge ? 1.0 : 0.12;
      else if (focusId) alpha = isFocusEdge ? 0.95 : 0.1;

      const relColor = isPathEdge
        ? th.pathColor
        : e.relation === 'wikilink'
          ? isFocusEdge
            ? th.highlightRing
            : th.edgeBase
          : RELATION_COLORS[e.relation] || th.edgeBase;

      ctx.save();
      ctx.globalAlpha = alpha;
      ctx.strokeStyle = relColor;
      ctx.lineWidth = isPathEdge ? 3.2 : isFocusEdge ? 2.1 : e.is_manual ? 1.8 : 1.25;
      if (e.is_semantic || e.relation === 'tagged') ctx.setLineDash([5, 4]);
      ctx.beginPath();
      ctx.moveTo(a.x, a.y);
      ctx.lineTo(b.x, b.y);
      ctx.stroke();

      // Đầu mũi tên nhỏ cho cạnh có hướng
      if (!e.is_semantic && (isFocusEdge || isPathEdge || this.cam.zoom >= 0.72)) {
        const angle = Math.atan2(b.y - a.y, b.x - a.x);
        const tipX = b.x - Math.cos(angle) * (b.radius + 3);
        const tipY = b.y - Math.sin(angle) * (b.radius + 3);
        const alen = isPathEdge ? 8 : 6;
        ctx.setLineDash([]);
        ctx.fillStyle = relColor;
        ctx.beginPath();
        ctx.moveTo(tipX, tipY);
        ctx.lineTo(tipX - alen * Math.cos(angle - 0.45), tipY - alen * Math.sin(angle - 0.45));
        ctx.lineTo(tipX - alen * Math.cos(angle + 0.45), tipY - alen * Math.sin(angle + 0.45));
        ctx.closePath();
        ctx.fill();
      }
      ctx.restore();
    }

    // 2. Vẽ các nút
    for (const n of this.nodes) {
      const isHover = n.id === focusId;
      const isSel = n.id === this.selectedId;
      const isNbr = focusNbrs ? focusNbrs.has(n.id) : false;
      const isOnPath = hasPath && this.pathNodeIds.has(n.id);

      let alpha = 1.0;
      if (hasPath) alpha = isOnPath ? 1.0 : 0.22;
      else if (focusId) alpha = isHover || isNbr ? 1.0 : 0.18;

      const fill = nodeBaseColor(n, this.colorMode);
      const r = n.radius;

      ctx.save();
      ctx.globalAlpha = alpha;

      // Vòng hào quang cho nút được chọn / đường đi ngắn nhất / trung tâm
      if (isSel || isHover || isOnPath || n.is_center) {
        ctx.beginPath();
        ctx.arc(n.x, n.y, r + 5.5, 0, Math.PI * 2);
        ctx.fillStyle = isOnPath ? 'rgba(245, 158, 11, 0.25)' : 'rgba(14, 165, 233, 0.24)';
        ctx.fill();
      }

      if (n.kind === 'doc') {
        // Tài liệu kho: Hình vuông bo góc màu ngọc lục bảo
        const s = r * 1.65;
        const rad = Math.max(3, r * 0.35);
        this._roundRect(ctx, n.x - s / 2, n.y - s / 2, s, s, rad);
        ctx.fillStyle = fill;
        ctx.fill();
        ctx.lineWidth = isSel ? 2.5 : 1.4;
        ctx.strokeStyle = isSel ? th.highlightRing : th.ring;
        ctx.stroke();
      } else if (n.note_type === 'moc') {
        // MOC Hub: Hình lục giác viền đôi
        this._hexagon(ctx, n.x, n.y, r + 1.2);
        ctx.fillStyle = fill;
        ctx.fill();
        ctx.lineWidth = 2;
        ctx.strokeStyle = isSel ? th.highlightRing : th.ring;
        ctx.stroke();
        ctx.beginPath();
        ctx.arc(n.x, n.y, r + 3.5, 0, Math.PI * 2);
        ctx.strokeStyle = fill;
        ctx.lineWidth = 1.2;
        ctx.stroke();
      } else if (n.kind === 'unresolved') {
        // Nút mờ (Ghost): Hình tròn rỗng viền nét đứt kiểu Obsidian
        ctx.beginPath();
        ctx.arc(n.x, n.y, r, 0, Math.PI * 2);
        ctx.fillStyle = th.bg;
        ctx.fill();
        ctx.setLineDash([3, 3]);
        ctx.lineWidth = 1.6;
        ctx.strokeStyle = th.ghostStroke;
        ctx.stroke();
      } else {
        // Ghi chú chuẩn & Thẻ
        ctx.beginPath();
        ctx.arc(n.x, n.y, r, 0, Math.PI * 2);
        ctx.fillStyle = fill;
        ctx.fill();
        ctx.lineWidth = isSel ? 2.4 : 1.2;
        ctx.strokeStyle = isSel ? th.highlightRing : th.ring;
        ctx.stroke();
      }

      // 3. Nhãn nút thông minh (hiện khi zoom đủ lớn, bậc cao, hoặc đang hover/chọn)
      const showLbl =
        this.showLabels &&
        (isHover ||
          isSel ||
          isOnPath ||
          n.is_center ||
          (this.mini && this.nodes.length <= 24) ||
          this.cam.zoom >= 0.85 ||
          (this.cam.zoom >= 0.5 && (n.degree >= 2 || n.note_type === 'moc')));
      if (showLbl) {
        const lbl = n.label.length > 34 ? n.label.slice(0, 32) + '…' : n.label;
        const fontSize = Math.max(9.5, Math.min(13, (this.mini ? 10 : 11.5) / Math.pow(this.cam.zoom, 0.25)));
        ctx.font = `${isHover || isSel || n.note_type === 'moc' ? '600' : '400'} ${fontSize}px "Segoe UI", system-ui, sans-serif`;
        ctx.textAlign = 'center';
        ctx.textBaseline = 'top';
        ctx.fillStyle = isHover || isSel || isOnPath ? th.label : th.labelMuted;
        ctx.fillText(lbl, n.x, n.y + r + 5);
      }

      ctx.restore();
    }

    ctx.restore();
    ctx.restore();
  }

  _roundRect(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.lineTo(x + w - r, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + r);
    ctx.lineTo(x + w, y + h - r);
    ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    ctx.lineTo(x + r, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - r);
    ctx.lineTo(x, y + r);
    ctx.quadraticCurveTo(x, y, x + r, y);
    ctx.closePath();
  }

  _hexagon(ctx, cx, cy, r) {
    ctx.beginPath();
    for (let i = 0; i < 6; i++) {
      const a = (Math.PI / 3) * i - Math.PI / 6;
      const px = cx + r * Math.cos(a);
      const py = cy + r * Math.sin(a);
      if (i === 0) ctx.moveTo(px, py);
      else ctx.lineTo(px, py);
    }
    ctx.closePath();
  }

  _posFromEvent(ev) {
    const rect = this.canvas.getBoundingClientRect();
    const pt = ev.touches && ev.touches[0] ? ev.touches[0] : ev;
    return { x: pt.clientX - rect.left, y: pt.clientY - rect.top };
  }

  _bindEvents() {
    const c = this.canvas;
    const onDown = (ev) => {
      const pos = this._posFromEvent(ev);
      const hit = this.hitTest(pos.x, pos.y);
      this._moved = false;
      if (hit) {
        this._dragNode = hit;
        const w = this.screenToWorld(pos.x, pos.y);
        hit.fx = w.x;
        hit.fy = w.y;
        this.reheat(0.45);
      } else {
        this._panning = true;
        this._panStart = { x: pos.x, y: pos.y, camX: this.cam.x, camY: this.cam.y };
      }
    };

    const onMove = (ev) => {
      const pos = this._posFromEvent(ev);
      if (this._dragNode) {
        this._moved = true;
        const w = this.screenToWorld(pos.x, pos.y);
        this._dragNode.fx = w.x;
        this._dragNode.fy = w.y;
        this._dragNode.x = w.x;
        this._dragNode.y = w.y;
        this.render();
        return;
      }
      if (this._panning) {
        const dx = pos.x - this._panStart.x;
        const dy = pos.y - this._panStart.y;
        if (Math.abs(dx) > 2 || Math.abs(dy) > 2) this._moved = true;
        this.cam.x = this._panStart.camX - dx / this.cam.zoom;
        this.cam.y = this._panStart.camY - dy / this.cam.zoom;
        this.render();
        return;
      }
      const hit = this.hitTest(pos.x, pos.y);
      const nextId = hit ? hit.id : '';
      if (nextId !== this.hoverId) {
        this.hoverId = nextId;
        c.style.cursor = hit ? 'pointer' : 'grab';
        this.onHoverChange(hit, pos);
        this.render();
      }
    };

    const onUp = () => {
      if (this._dragNode) {
        const clicked = !this._moved ? this._dragNode : null;
        this._dragNode = null;
        if (clicked) {
          this.selectedId = clicked.id;
          this.render();
          this.onSelect(clicked);
        }
      }
      this._panning = false;
    };

    c.addEventListener('mousedown', onDown);
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
    c.addEventListener(
      'wheel',
      (ev) => {
        ev.preventDefault();
        const pos = this._posFromEvent(ev);
        const factor = ev.deltaY < 0 ? 1.14 : 0.88;
        this.zoomBy(factor, pos.x, pos.y);
      },
      { passive: false }
    );
    c.addEventListener('dblclick', (ev) => {
      const pos = this._posFromEvent(ev);
      const hit = this.hitTest(pos.x, pos.y);
      if (hit) this.onDoubleClick(hit);
    });
    // Hỗ trợ cảm ứng cơ bản cho Android
    c.addEventListener('touchstart', onDown, { passive: true });
    c.addEventListener('touchmove', onMove, { passive: true });
    c.addEventListener('touchend', onUp, { passive: true });
  }
}

// ============================================================================
// 2. TRÌNH HIỂN THỊ MARKDOWN OBSIDIAN (WIKILINKS, EMBEDS, CALLOUTS, #TAGS)
// ============================================================================
function renderObsidianMarkdown(rawMd, resolvedTitleSet) {
  let md = String(rawMd || '');
  let propsHtml = '';

  // Trích xuất YAML frontmatter thành bảng Properties gọn gàng
  const fmMatch = md.match(/^---\s*\r?\n([\s\S]*?)\r?\n---\s*(?:\r?\n|$)/);
  if (fmMatch) {
    const lines = fmMatch[1].split(/\r?\n/).filter((l) => l.trim() && !l.trim().startsWith('#'));
    const chips = lines
      .map((l) => {
        const idx = l.indexOf(':');
        if (idx === -1) return '';
        const k = l.slice(0, idx).trim();
        const v = l.slice(idx + 1).trim();
        return `<span class="brain-prop-chip"><strong>${esc(k)}</strong>: ${esc(v || '…')}</span>`;
      })
      .filter(Boolean)
      .join('');
    if (chips) propsHtml = `<div class="brain-props-bar">${chips}</div>`;
    md = md.slice(fmMatch[0].length);
  }

  // Bảo vệ fenced code blocks trước khi escape HTML
  const codeBlocks = [];
  md = md.replace(/```([\w-]*)\n([\s\S]*?)```/g, (_m, lang, code) => {
    const idx = codeBlocks.length;
    codeBlocks.push(`<pre class="brain-md-code" data-lang="${esc(lang)}"><code>${esc(code)}</code></pre>`);
    return `@@CODEBLOCK_${idx}@@`;
  });

  // Escape toàn bộ văn bản trước khi biến đổi cú pháp an toàn
  let html = esc(md);

  // Semantic typed links (`supports:: [[Target|Alias]]`) & Embeds (`![[Target]]`) & Standard `[[Target]]`
  html = html.replace(
    /(?:([A-Za-z_][A-Za-z0-9_-]{1,24})\s*::\s*)?(!?)\[\[([^\]|#\r\n]+?)(?:#([^\]|\r\n]+))?(?:\|([^\]\r\n]+))?\]\]/g,
    (_m, rel, embed, target, sub, alias) => {
      const cleanTarget = target.trim();
      const label = (alias || cleanTarget).trim();
      const exists = resolvedTitleSet.has(cleanTarget.toLowerCase());
      const relBadge = rel ? `<span class="brain-rel-tag rel-${esc(rel.toLowerCase())}">${esc(RELATION_LABELS[rel.toLowerCase()] || rel)}</span> ` : '';
      if (embed) {
        return `<div class="brain-embed-card" data-wiki-target="${esc(cleanTarget)}"><span class="brain-embed-label">Nhúng</span> <strong>${esc(label)}</strong></div>`;
      }
      const cls = exists ? 'brain-wikilink resolved' : 'brain-wikilink ghost';
      const subText = sub ? `<span class="brain-wiki-sub">#${esc(sub)}</span>` : '';
      return `${relBadge}<button type="button" class="${cls}" data-wiki-target="${esc(cleanTarget)}" title="${exists ? 'Mở nút tri thức' : 'Chủ đề chưa tạo — nhấn để tạo ghi chú mới'}">${esc(label)}${subText}</button>`;
    }
  );

  // Callouts kiểu Obsidian (`> [!quote] Tiêu đề`)
  html = html.replace(
    /^&gt;\s*\[!(\w+)\]\s*(.*)$/gm,
    (_m, kind, title) => `<div class="brain-callout callout-${esc(kind.toLowerCase())}"><strong>${esc(kind.toUpperCase())}</strong> ${title}</div>`
  );
  html = html.replace(/^&gt;\s?(.*)$/gm, '<blockquote class="brain-md-quote">$1</blockquote>');

  // Headings
  html = html.replace(/^###\s+(.+)$/gm, '<h4>$1</h4>');
  html = html.replace(/^##\s+(.+)$/gm, '<h3>$1</h3>');
  html = html.replace(/^#\s+(.+)$/gm, '<h2>$1</h2>');

  // Task list & Bullet list
  html = html.replace(/^- \[x\]\s+(.+)$/gim, '<div class="brain-md-task done">☑ $1</div>');
  html = html.replace(/^- \[ \]\s+(.+)$/gm, '<div class="brain-md-task">☐ $1</div>');
  html = html.replace(/^- (.+)$/gm, '<div class="brain-md-li">• $1</div>');

  // Inline formatting: code, bold, italic, #tags
  html = html.replace(/`([^`\n]+)`/g, '<code>$1</code>');
  html = html.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');
  html = html.replace(/\*([^*\n]+)\*/g, '<em>$1</em>');
  html = html.replace(
    /(^|[\s(>])#([A-Za-z0-9_\u00C0-\u1EF9][A-Za-z0-9_\-/\u00C0-\u1EF9]{0,60})/g,
    '$1<button type="button" class="brain-inline-tag" data-filter-tag="$2">#$2</button>'
  );

  // Xuống dòng
  html = html.replace(/\n{2,}/g, '</p><p>').replace(/\n/g, '<br />');
  html = `<p>${html}</p>`.replace(/<p>\s*<\/p>/g, '');

  // Khôi phục code blocks
  codeBlocks.forEach((blk, idx) => {
    html = html.replace(`@@CODEBLOCK_${idx}@@`, blk);
  });

  return propsHtml + `<div class="brain-md-rendered">${html}</div>`;
}

// ============================================================================
// 3. TRẠNG THÁI & ĐIỀU PHỐI SECOND BRAIN STUDIO
// ============================================================================
const state = {
  initialized: false,
  mode: 'split', // 'graph' | 'split' | 'editor'
  graphMode: 'global', // 'global' | 'local'
  localCenter: '',
  localDepth: 2,
  notes: [],
  templates: [],
  analytics: null,
  graphData: { nodes: [], edges: [], stats: {} },
  activeNote: null,
  activeNodeCtx: null,
  filterType: '',
  filterTag: '',
  filterQuery: '',
  filterPinned: false,
  includeDocs: true,
  includeTags: false,
  includeUnresolved: true,
  includeSemantic: false,
  colorMode: 'type',
  mainGraph: null,
  miniGraph: null,
  acItems: [],
  acIdx: 0,
  acRange: null,
  acTimer: null,
};

function resolvedTitleSet() {
  const s = new Set();
  for (const n of state.notes) {
    if (n.title) s.add(String(n.title).toLowerCase());
    for (const al of n.aliases || []) s.add(String(al).toLowerCase());
  }
  for (const gn of state.graphData.nodes || []) {
    if (gn.kind === 'doc' && gn.label) {
      s.add(String(gn.label).toLowerCase());
      const dot = gn.label.lastIndexOf('.');
      if (dot > 0) s.add(gn.label.slice(0, dot).toLowerCase());
    }
  }
  return s;
}

function setWorkspaceMode(mode) {
  state.mode = mode;
  const center = document.getElementById('brainCenterArea');
  if (center) center.setAttribute('data-mode', mode);
  document.querySelectorAll('[data-brain-mode]').forEach((btn) => {
    btn.classList.toggle('active', btn.getAttribute('data-brain-mode') === mode);
  });
  setTimeout(() => {
    state.mainGraph?.resize();
    state.miniGraph?.resize();
  }, 40);
}

async function refreshTemplates() {
  const { ok, data } = await api('/api/brain/templates');
  if (!ok || !data?.templates) return;
  state.templates = data.templates;
  const sel = document.getElementById('brainTemplateSel');
  if (!sel) return;
  sel.innerHTML =
    '<option value="">Áp dụng mẫu (Template)...</option>' +
    state.templates.map((t) => `<option value="${esc(t.template_id)}">${esc(t.name)}</option>`).join('');
}

async function refreshNotesList() {
  const qs = new URLSearchParams();
  if (state.filterType) qs.set('note_type', state.filterType);
  if (state.filterTag) qs.set('tag', state.filterTag);
  if (state.filterQuery) qs.set('q', state.filterQuery);
  if (state.filterPinned) qs.set('pinned', 'true');
  qs.set('limit', '200');
  const { ok, data } = await api('/api/brain/notes?' + qs.toString());
  if (!ok || !data?.notes) return;
  state.notes = data.notes;
  renderNotesList();
  renderTagCloud();
}

function renderNotesList() {
  const box = document.getElementById('brainNotesList');
  if (!box) return;
  const activeId = state.activeNote?.note_id || '';
  if (!state.notes.length) {
    box.innerHTML =
      '<div class="brain-empty">Chưa có ghi chú nào. Nhấn <strong>+ Ghi chú</strong>, <strong>Hôm nay</strong> hoặc nhập ý tưởng nhanh ở trên!</div>';
    return;
  }
  box.innerHTML = state.notes
    .map(
      (n) => `
    <button type="button" class="brain-note-item ${n.note_id === activeId ? 'active' : ''}" data-open-note="${esc(n.note_id)}">
      <div class="brain-note-item-top">
        <span class="brain-type-dot type-${esc(n.note_type || 'permanent')}" title="${esc(NOTE_TYPE_LABELS[n.note_type] || n.note_type)}"></span>
        <span class="brain-note-title">${n.is_pinned ? '★ ' : ''}${esc(n.title)}</span>
      </div>
      <div class="brain-note-meta">
        <span>${esc(NOTE_TYPE_LABELS[n.note_type] || n.note_type)}</span>
        <span>↗ ${n.out_count || 0} · ↙ ${n.backlink_count || 0}</span>
      </div>
    </button>`
    )
    .join('');

  box.querySelectorAll('[data-open-note]').forEach((el) => {
    el.addEventListener('click', () => openNoteById(el.getAttribute('data-open-note')));
  });
}

function renderTagCloud() {
  const box = document.getElementById('brainTagCloud');
  if (!box) return;
  const counts = new Map();
  for (const n of state.notes) {
    for (const t of n.tags || []) counts.set(t, (counts.get(t) || 0) + 1);
  }
  const sorted = [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 14);
  if (!sorted.length) {
    box.innerHTML = '<span style="font-size:11px;color:var(--muted);">Thêm #thẻ trong ghi chú để lọc nhanh</span>';
    return;
  }
  box.innerHTML =
    (state.filterTag ? `<button type="button" class="brain-tag-chip active" data-tag-clear="1">✕ #${esc(state.filterTag)}</button>` : '') +
    sorted
      .map(
        ([t, cnt]) =>
          `<button type="button" class="brain-tag-chip ${state.filterTag === t ? 'active' : ''}" data-tag-pick="${esc(t)}">#${esc(t)} <span>${cnt}</span></button>`
      )
      .join('');
  box.querySelectorAll('[data-tag-pick]').forEach((el) => {
    el.addEventListener('click', () => {
      const tg = el.getAttribute('data-tag-pick');
      state.filterTag = state.filterTag === tg ? '' : tg;
      refreshNotesList();
      refreshGraph();
    });
  });
  box.querySelector('[data-tag-clear]')?.addEventListener('click', () => {
    state.filterTag = '';
    refreshNotesList();
    refreshGraph();
  });
}

async function refreshGraph() {
  const qs = new URLSearchParams();
  if (state.graphMode === 'local' && state.localCenter) {
    qs.set('center', state.localCenter);
    qs.set('depth', String(state.localDepth));
  }
  qs.set('include_docs', state.includeDocs ? 'true' : 'false');
  qs.set('include_tags', state.includeTags ? 'true' : 'false');
  qs.set('include_unresolved', state.includeUnresolved ? 'true' : 'false');
  qs.set('include_semantic', state.includeSemantic ? 'true' : 'false');
  if (state.filterType) qs.set('note_type', state.filterType);
  if (state.filterTag) qs.set('tag', state.filterTag);
  if (state.filterQuery) qs.set('q', state.filterQuery);

  const { ok, data } = await api('/api/brain/graph?' + qs.toString());
  if (!ok || !data?.ok) return;
  state.graphData = data;

  const badge = document.getElementById('brainGraphStatsBadge');
  if (badge && data.stats) {
    const modeLbl = data.mode === 'local' ? `Cục bộ (d=${data.depth})` : 'Toàn cục';
    badge.textContent = `${modeLbl} · ${data.stats.node_count} nút · ${data.stats.edge_count} liên kết · ${data.stats.community_count} cụm`;
  }
  const localBanner = document.getElementById('brainLocalBanner');
  if (localBanner) {
    localBanner.style.display = state.graphMode === 'local' && state.localCenter ? 'flex' : 'none';
  }
  if (state.mainGraph) {
    state.mainGraph.colorMode = state.colorMode;
    state.mainGraph.setData(data.nodes || [], data.edges || [], {
      selectedId: state.activeNodeCtx?.node?.canonical_id || '',
    });
  }
}

async function refreshAnalytics() {
  const { ok, data } = await api('/api/brain/analytics');
  if (!ok || !data?.ok) return;
  state.analytics = data;

  const scoreEl = document.getElementById('brainHealthScore');
  if (scoreEl) scoreEl.textContent = `${data.health_score}/100`;
  const kpiEl = document.getElementById('brainHealthMini');
  if (kpiEl && data.summary) {
    kpiEl.textContent = `${data.summary.total_notes} ghi chú · ${data.summary.total_edges} cạnh · ${data.summary.orphan_count} cô lập`;
  }

  const panel = document.getElementById('brainInsightsBody');
  if (!panel) return;
  const hubsHtml =
    (data.top_hubs || [])
      .slice(0, 6)
      .map(
        (h) => `
      <button type="button" class="brain-insight-row" data-ins-kind="${esc(h.kind)}" data-ins-id="${esc(h.id)}">
        <span>${esc(h.label)}</span>
        <span class="pill info">bậc ${h.degree}</span>
      </button>`
      )
      .join('') || '<div class="brain-muted-sm">Chưa có nút trung tâm.</div>';

  const orphansHtml =
    (data.orphans || [])
      .slice(0, 6)
      .map(
        (o) => `
      <button type="button" class="brain-insight-row" data-ins-kind="note" data-ins-id="${esc(o.id)}">
        <span>${esc(o.label)}</span>
        <span class="pill warn">Cô lập</span>
      </button>`
      )
      .join('') || '<div class="brain-muted-sm">Tuyệt vời — không có ghi chú cô lập!</div>';

  const ghostsHtml =
    (data.ghost_topics || [])
      .slice(0, 6)
      .map(
        (g) => `
      <button type="button" class="brain-insight-row" data-create-ghost="${esc(g.label)}">
        <span>[[${esc(g.label)}]]</span>
        <span class="pill">+ Tạo (${g.mentions})</span>
      </button>`
      )
      .join('') || '<div class="brain-muted-sm">Không có liên kết mờ chưa tạo.</div>';

  panel.innerHTML = `
    <div class="brain-insight-group">
      <div class="brain-insight-title">Nút Trung Tâm (PageRank Hubs)</div>
      ${hubsHtml}
    </div>
    <div class="brain-insight-group">
      <div class="brain-insight-title">Ghi chú Cô lập (Orphans · ${data.summary?.orphan_count || 0})</div>
      ${orphansHtml}
    </div>
    <div class="brain-insight-group">
      <div class="brain-insight-title">Chủ đề Mờ cần viết (Ghost Topics · ${data.summary?.unresolved_count || 0})</div>
      ${ghostsHtml}
    </div>`;

  panel.querySelectorAll('[data-ins-id]').forEach((el) => {
    el.addEventListener('click', () => openEntity(el.getAttribute('data-ins-kind'), el.getAttribute('data-ins-id')));
  });
  panel.querySelectorAll('[data-create-ghost]').forEach((el) => {
    el.addEventListener('click', () => createNoteFromGhost(el.getAttribute('data-create-ghost')));
  });
}

async function openNoteById(noteId) {
  if (!noteId) return;
  const { ok, data } = await api(`/api/brain/node?kind=note&id=${encodeURIComponent(noteId)}&suggest=true`);
  if (!ok || !data?.ok) return;
  const node = data.node || {};
  state.activeNote = node;
  state.activeNodeCtx = data;
  populateEditor(node);
  renderInspector(data);
  renderNotesList();
  loadMiniLocalGraph(`note:${node.note_id || noteId}`);
  if (state.mainGraph) {
    state.mainGraph.selectedId = `note:${node.note_id || noteId}`;
    state.mainGraph.render();
  }
}

async function openEntity(kind, id, label = '') {
  if (kind === 'note') {
    await openNoteById(id);
    if (state.mode === 'graph') setWorkspaceMode('split');
    return;
  }
  if (kind === 'unresolved') {
    await createNoteFromGhost(label || id);
    return;
  }
  if (kind === 'tag') {
    state.filterTag = id;
    await Promise.all([refreshNotesList(), refreshGraph()]);
    return;
  }
  // Tài liệu kho (`doc`)
  const { ok, data } = await api(`/api/brain/node?kind=doc&id=${encodeURIComponent(id)}&suggest=true`);
  if (!ok || !data?.ok) return;
  state.activeNodeCtx = data;
  renderInspector(data);
  loadMiniLocalGraph(`doc:${data.node?.id || id}`);
  if (state.mainGraph) {
    state.mainGraph.selectedId = `doc:${data.node?.id || id}`;
    state.mainGraph.render();
  }
}

async function createNoteFromGhost(title) {
  const clean = String(title || '').trim();
  if (!clean) return;
  const { ok, data } = await api('/api/brain/notes', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      title: clean,
      note_type: 'permanent',
      body_md: `---\ntype: permanent\ntags: [second-brain/zettelkasten]\n---\n\n## ${clean}\n\n`,
    }),
  });
  if (!ok || !data?.note) {
    toast('Không thể tạo ghi chú từ chủ đề mờ.', 'err');
    return;
  }
  toast(`Đã khởi tạo ghi chú "[[${clean}]]" — mọi liên kết mờ đã tự kết nối!`, 'ok');
  await Promise.all([refreshNotesList(), refreshGraph(), refreshAnalytics()]);
  await openNoteById(data.note.note_id);
  if (state.mode === 'graph') setWorkspaceMode('split');
}

function populateEditor(note) {
  const titleEl = document.getElementById('brainNoteTitle');
  const typeEl = document.getElementById('brainNoteType');
  const bodyEl = document.getElementById('brainNoteBody');
  const pinBtn = document.getElementById('brainNotePinBtn');
  const docLbl = document.getElementById('brainNoteDocBadge');

  if (titleEl) titleEl.value = note?.title || '';
  if (typeEl) typeEl.value = note?.note_type || 'permanent';
  if (bodyEl) bodyEl.value = note?.body_md || '';
  if (pinBtn) {
    pinBtn.classList.toggle('active', Boolean(note?.is_pinned));
    pinBtn.textContent = note?.is_pinned ? '★ Đã ghim' : '☆ Ghim';
  }
  if (docLbl) {
    docLbl.textContent = note?.doc_uid ? `Gắn tài liệu: ${note.doc_uid.slice(0, 12)}…` : 'Ghi chú độc lập';
  }
  updateLivePreview();
}

function updateLivePreview() {
  const pv = document.getElementById('brainNotePreview');
  const bodyEl = document.getElementById('brainNoteBody');
  if (!pv || !bodyEl) return;
  pv.innerHTML = renderObsidianMarkdown(bodyEl.value, resolvedTitleSet());
  pv.querySelectorAll('[data-wiki-target]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const target = btn.getAttribute('data-wiki-target');
      if (!target) return;
      const found = state.notes.find(
        (n) =>
          String(n.title).toLowerCase() === target.toLowerCase() ||
          (n.aliases || []).some((a) => String(a).toLowerCase() === target.toLowerCase())
      );
      if (found) {
        await openNoteById(found.note_id);
        return;
      }
      const docNode = (state.graphData.nodes || []).find(
        (n) => n.kind === 'doc' && (n.label.toLowerCase() === target.toLowerCase() || n.label.replace(/\.[^.]+$/, '').toLowerCase() === target.toLowerCase())
      );
      if (docNode) {
        await openEntity('doc', docNode.raw_id);
        return;
      }
      await createNoteFromGhost(target);
    });
  });
  pv.querySelectorAll('[data-filter-tag]').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.filterTag = btn.getAttribute('data-filter-tag') || '';
      refreshNotesList();
      refreshGraph();
    });
  });
}

async function saveActiveNote() {
  const titleEl = document.getElementById('brainNoteTitle');
  const typeEl = document.getElementById('brainNoteType');
  const bodyEl = document.getElementById('brainNoteBody');
  const title = (titleEl?.value || '').trim();
  if (!title) {
    toast('Vui lòng nhập tiêu đề ghi chú.', 'warn');
    return;
  }
  const payload = {
    note_id: state.activeNote?.note_id || '',
    title,
    note_type: typeEl?.value || 'permanent',
    body_md: bodyEl?.value || '',
    doc_uid: state.activeNote?.doc_uid || '',
    is_pinned: Boolean(state.activeNote?.is_pinned),
  };
  const { ok, data } = await api('/api/brain/notes', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!ok || !data?.note) {
    toast(data?.detail || 'Không thể lưu ghi chú.', 'err');
    return;
  }
  state.activeNote = data.note;
  toast(`Đã lưu "${data.note.title}" & cập nhật Mạng Tri Thức`, 'ok', 2400);
  await Promise.all([refreshNotesList(), refreshGraph(), refreshAnalytics()]);
  await openNoteById(data.note.note_id);
}

async function safeRenameActiveNote() {
  if (!state.activeNote?.note_id) {
    toast('Hãy mở một ghi chú trước khi đổi tên an toàn.', 'warn');
    return;
  }
  const inp = document.getElementById('brainNoteTitle');
  const newTitle = (inp?.value || '').trim();
  if (!newTitle || newTitle === state.activeNote.title) {
    toast('Hãy sửa tiêu đề mới trong ô tiêu đề rồi nhấn "Đổi tên & Cập nhật Link".', 'info');
    return;
  }
  const { ok, data } = await api('/api/brain/notes/rename', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ note_id: state.activeNote.note_id, new_title: newTitle }),
  });
  if (!ok || !data?.ok) {
    toast(data?.detail || 'Không thể đổi tên ghi chú.', 'err');
    return;
  }
  toast(
    `Đã đổi tên "${data.old_title}" → "${data.new_title}" (tự cập nhật ${data.updated_notes_count} ghi chú liên quan)`,
    'ok'
  );
  await Promise.all([refreshNotesList(), refreshGraph(), refreshAnalytics()]);
  await openNoteById(state.activeNote.note_id);
}

async function deleteActiveNote() {
  if (!state.activeNote?.note_id) return;
  const yes =
    typeof globalThis.showConfirmModal === 'function'
      ? await globalThis.showConfirmModal({
          title: 'Xóa ghi chú Second Brain',
          message: `Xóa "${state.activeNote.title}"? Các liên kết từ ghi chú khác sẽ tự chuyển thành nút mờ để không mất dấu vết.`,
          confirmText: 'Xóa ghi chú',
          danger: true,
        })
      : true;
  if (!yes) return;
  const { ok } = await api(`/api/notes/${encodeURIComponent(state.activeNote.note_id)}`, { method: 'DELETE' });
  if (!ok) {
    toast('Không thể xóa ghi chú.', 'err');
    return;
  }
  state.activeNote = null;
  state.activeNodeCtx = null;
  populateEditor({ title: '', note_type: 'permanent', body_md: '' });
  toast('Đã xóa ghi chú.', 'ok');
  await Promise.all([refreshNotesList(), refreshGraph(), refreshAnalytics()]);
}

async function loadMiniLocalGraph(centerCanonicalId) {
  if (!state.miniGraph || !centerCanonicalId) return;
  const { ok, data } = await api(
    `/api/brain/graph?center=${encodeURIComponent(centerCanonicalId)}&depth=1&include_docs=true&include_unresolved=true`
  );
  if (!ok || !data?.ok) return;
  state.miniGraph.setData(data.nodes || [], data.edges || [], { selectedId: centerCanonicalId });
}

function renderInspector(ctx) {
  const head = document.getElementById('brainInspectorTitle');
  const sub = document.getElementById('brainInspectorSub');
  const outBox = document.getElementById('brainOutLinks');
  const backBox = document.getElementById('brainBacklinks');
  const unlBox = document.getElementById('brainUnlinkedMentions');
  const suggBox = document.getElementById('brainAiSuggestions');
  if (!ctx || !ctx.node) return;

  const node = ctx.node;
  if (head) head.textContent = node.label || node.title || node.id;
  if (sub) {
    const kindLbl = node.kind === 'doc' ? 'Tài liệu kho' : NOTE_TYPE_LABELS[node.note_type] || node.kind;
    sub.textContent = `${kindLbl} · ↗ ${ctx.outgoing_links?.length || 0} đi · ↙ ${ctx.backlinks?.length || 0} ngược`;
  }

  // 1. Outgoing Links
  if (outBox) {
    const items = ctx.outgoing_links || [];
    outBox.innerHTML = items.length
      ? items
          .map(
            (l) => `
          <div class="brain-link-row">
            <button type="button" class="brain-link-btn" data-jump-kind="${esc(l.target_kind)}" data-jump-id="${esc(l.target_id)}" data-jump-label="${esc(l.target_label)}">
              <span class="brain-rel-tag rel-${esc(l.relation)}">${esc(RELATION_LABELS[l.relation] || l.relation)}</span>
              <span class="brain-link-name">${esc(l.target_label)}</span>
            </button>
            ${l.is_manual ? `<button type="button" class="brain-del-edge" data-del-edge="${l.link_id}" title="Xóa liên kết thủ công">×</button>` : ''}
          </div>`
          )
          .join('')
      : '<div class="brain-muted-sm">Chưa có liên kết đi. Gõ <code>[[</code> trong trình soạn thảo để liên kết!</div>';
  }

  // 2. Backlinks kèm đoạn trích ngữ cảnh
  if (backBox) {
    const bls = ctx.backlinks || [];
    backBox.innerHTML = bls.length
      ? bls
          .map(
            (b) => `
          <div class="brain-backlink-card" data-jump-kind="${esc(b.source_kind)}" data-jump-id="${esc(b.source_id)}">
            <div class="brain-backlink-head">
              <strong>${esc(b.title)}</strong>
              <span class="brain-rel-tag rel-${esc(b.relation)}">${esc(RELATION_LABELS[b.relation] || b.relation)}</span>
            </div>
            ${b.context_snippet ? `<div class="brain-backlink-snip">${esc(b.context_snippet)}</div>` : ''}
          </div>`
          )
          .join('')
      : '<div class="brain-muted-sm">Chưa có tài liệu hoặc ghi chú nào trỏ về đây.</div>';
  }

  // 3. Unlinked Mentions (chuyển đổi 1 chạm!)
  if (unlBox) {
    const mns = ctx.unlinked_mentions || [];
    unlBox.innerHTML = mns.length
      ? mns
          .map(
            (m) => `
          <div class="brain-mention-card">
            <div class="brain-backlink-head">
              <strong>${esc(m.source_title)}</strong>
              <button type="button" class="btn secondary sm" data-conv-src="${esc(m.source_note_id)}" data-conv-term="${esc(m.matched_term)}" data-conv-target="${esc(node.label || node.title)}">+ Nối [[Link]]</button>
            </div>
            <div class="brain-backlink-snip">${esc(m.context_snippet)}</div>
          </div>`
          )
          .join('')
      : '<div class="brain-muted-sm">Không phát hiện đề cập nào bị bỏ sót.</div>';
  }

  // 4. AI Semantic Suggestions
  if (suggBox) {
    const sgs = ctx.suggestions || [];
    suggBox.innerHTML = sgs.length
      ? sgs
          .map(
            (s) => `
          <div class="brain-sugg-card">
            <div class="brain-backlink-head">
              <button type="button" class="brain-link-btn" data-jump-kind="${esc(s.kind)}" data-jump-id="${esc(s.id)}">
                <strong>${esc(s.label)}</strong>
              </button>
              <span class="pill ok">${s.percent}%</span>
            </div>
            <div class="brain-muted-sm" style="margin:3px 0 6px;">${esc((s.reasons || []).join(' · '))}</div>
            <div class="row-actions">
              <button type="button" class="btn secondary sm" data-sugg-insert="${esc(s.insert_text)}">+ Chèn [[Link]]</button>
              <button type="button" class="btn secondary sm" data-sugg-connect-kind="${esc(s.kind)}" data-sugg-connect-id="${esc(s.id)}">+ Nối cạnh</button>
            </div>
          </div>`
          )
          .join('')
      : '<div class="brain-muted-sm">Viết thêm nội dung hoặc thẻ #tag để nhận gợi ý liên kết ngữ nghĩa ngoại tuyến.</div>';
  }

  // Gắn sự kiện click
  const inspector = document.getElementById('brainInspector');
  if (!inspector) return;
  inspector.querySelectorAll('[data-jump-id]').forEach((el) => {
    el.addEventListener('click', () =>
      openEntity(el.getAttribute('data-jump-kind'), el.getAttribute('data-jump-id'), el.getAttribute('data-jump-label') || '')
    );
  });
  inspector.querySelectorAll('[data-del-edge]').forEach((el) => {
    el.addEventListener('click', async () => {
      const lid = el.getAttribute('data-del-edge');
      const { ok } = await api(`/api/brain/links/${encodeURIComponent(lid)}`, { method: 'DELETE' });
      if (ok) {
        toast('Đã xóa cạnh liên kết.', 'info');
        await Promise.all([refreshGraph(), refreshAnalytics(), openEntity(node.kind, node.id)]);
      }
    });
  });
  inspector.querySelectorAll('[data-conv-src]').forEach((el) => {
    el.addEventListener('click', async () => {
      const { ok, data } = await api('/api/brain/links/convert-mention', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          source_note_id: el.getAttribute('data-conv-src'),
          target_title: el.getAttribute('data-conv-target'),
          matched_term: el.getAttribute('data-conv-term'),
        }),
      });
      if (ok && data?.ok) {
        toast(`Đã chuyển thành ${data.replacement}!`, 'ok');
        await Promise.all([refreshGraph(), refreshAnalytics(), openEntity(node.kind, node.id)]);
      }
    });
  });
  inspector.querySelectorAll('[data-sugg-insert]').forEach((el) => {
    el.addEventListener('click', () => {
      const bodyEl = document.getElementById('brainNoteBody');
      if (!bodyEl || !state.activeNote) {
        toast('Hãy mở 1 ghi chú trong trình soạn thảo để chèn [[Wikilink]].', 'info');
        return;
      }
      const txt = el.getAttribute('data-sugg-insert');
      bodyEl.value = (bodyEl.value ? bodyEl.value.trimEnd() + '\n' : '') + `- related:: ${txt}\n`;
      updateLivePreview();
      toast(`Đã chèn ${txt} — nhấn Lưu (Ctrl+S) để nối vào đồ thị!`, 'ok');
    });
  });
  inspector.querySelectorAll('[data-sugg-connect-id]').forEach((el) => {
    el.addEventListener('click', async () => {
      const tk = el.getAttribute('data-sugg-connect-kind');
      const tid = el.getAttribute('data-sugg-connect-id');
      const { ok } = await api('/api/brain/links', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          source_kind: node.kind,
          source_id: node.id,
          target_kind: tk,
          target_id: tid,
          relation: 'related',
          context_snippet: 'Liên kết ngữ nghĩa từ gợi ý AI ngoại tuyến',
        }),
      });
      if (ok) {
        toast('Đã nối cạnh liên kết ngữ nghĩa!', 'ok');
        await Promise.all([refreshGraph(), refreshAnalytics(), openEntity(node.kind, node.id)]);
      }
    });
  });
}

// ============================================================================
// 4. GỢI Ý TỨC THÌ `[[` WIKILINK AUTOCOMPLETE TRONG TRÌNH SOẠN THẢO
// ============================================================================
function closeAutocomplete() {
  const pop = document.getElementById('brainWikiAutocomplete');
  if (pop) pop.style.display = 'none';
  state.acItems = [];
  state.acRange = null;
}

function applyAutocomplete(item) {
  const ta = document.getElementById('brainNoteBody');
  if (!ta || !state.acRange || !item) return;
  const val = ta.value;
  const before = val.slice(0, state.acRange.start);
  const after = val.slice(state.acRange.end);
  const insert = item.insert_text || `[[${item.title}]]`;
  ta.value = before + insert + after;
  const pos = before.length + insert.length;
  ta.setSelectionRange(pos, pos);
  ta.focus();
  closeAutocomplete();
  updateLivePreview();
}

function renderAutocomplete() {
  const pop = document.getElementById('brainWikiAutocomplete');
  if (!pop) return;
  if (!state.acItems.length) {
    pop.style.display = 'none';
    return;
  }
  pop.style.display = 'block';
  pop.innerHTML = state.acItems
    .map(
      (it, idx) => `
    <button type="button" class="brain-ac-item ${idx === state.acIdx ? 'active' : ''}" data-ac-idx="${idx}">
      <span class="brain-ac-kind kind-${esc(it.kind)}">${it.kind === 'doc' ? 'TỆP' : 'NOTE'}</span>
      <span class="brain-ac-title">${esc(it.title)}</span>
      <span class="brain-ac-sub">${esc(it.subtitle || '')}</span>
    </button>`
    )
    .join('');
  pop.querySelectorAll('[data-ac-idx]').forEach((el) => {
    el.addEventListener('mousedown', (ev) => {
      ev.preventDefault();
      applyAutocomplete(state.acItems[Number(el.getAttribute('data-ac-idx'))]);
    });
  });
}

function handleEditorInputForWikilink() {
  updateLivePreview();
  const ta = document.getElementById('brainNoteBody');
  if (!ta) return;
  const pos = ta.selectionStart || 0;
  const prefix = ta.value.slice(Math.max(0, pos - 80), pos);
  const m = prefix.match(/\[\[([^\]\n]{0,60})$/);
  if (!m) {
    closeAutocomplete();
    return;
  }
  const query = m[1];
  state.acRange = { start: pos - m[0].length, end: pos };
  clearTimeout(state.acTimer);
  state.acTimer = setTimeout(async () => {
    const { ok, data } = await api(`/api/brain/search?q=${encodeURIComponent(query)}&limit=10`);
    if (!ok || !data?.results) return;
    state.acItems = data.results;
    state.acIdx = 0;
    renderAutocomplete();
  }, 110);
}

// ============================================================================
// 5. GẮN SỰ KIỆN & KHỞI TẠO TAB MẠNG TRI THỨC
// ============================================================================
function bindSecondBrainEvents() {
  const canvas = document.getElementById('brainGraphCanvas');
  const miniCanvas = document.getElementById('brainMiniGraphCanvas');

  if (canvas) {
    state.mainGraph = new ForceGraphCanvas(canvas, {
      onSelect: (node) => openEntity(node.kind, node.raw_id, node.label),
      onDoubleClick: (node) => {
        if (node.kind === 'unresolved') {
          createNoteFromGhost(node.label);
        } else if (node.kind === 'note') {
          openNoteById(node.raw_id);
          setWorkspaceMode('split');
        } else if (node.kind === 'doc') {
          state.graphMode = 'local';
          state.localCenter = node.id;
          refreshGraph();
        }
      },
      onHoverChange: (node) => {
        const tip = document.getElementById('brainGraphHoverTip');
        if (!tip) return;
        if (!node) {
          tip.style.display = 'none';
          return;
        }
        tip.style.display = 'block';
        tip.textContent = `${node.label} (${NOTE_TYPE_LABELS[node.note_type] || node.kind} · bậc ${node.degree})`;
      },
    });
  }
  if (miniCanvas) {
    state.miniGraph = new ForceGraphCanvas(miniCanvas, {
      mini: true,
      onSelect: (node) => openEntity(node.kind, node.raw_id, node.label),
    });
  }

  window.addEventListener('resize', () => {
    state.mainGraph?.resize();
    state.miniGraph?.resize();
  });

  // Mode buttons (Đồ thị / Chia đôi / Soạn thảo)
  document.querySelectorAll('[data-brain-mode]').forEach((btn) => {
    btn.addEventListener('click', () => setWorkspaceMode(btn.getAttribute('data-brain-mode')));
  });

  // Quick Actions: Ghi chú mới, Daily Note, Auto-MOC, Rebuild Graph
  document.getElementById('brainNewNoteBtn')?.addEventListener('click', () => {
    state.activeNote = null;
    populateEditor({ title: '', note_type: 'permanent', body_md: '' });
    if (state.mode === 'graph') setWorkspaceMode('split');
    document.getElementById('brainNoteTitle')?.focus();
  });

  document.getElementById('brainDailyNoteBtn')?.addEventListener('click', async () => {
    const { ok, data } = await api('/api/brain/daily', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({}),
    });
    if (ok && data?.note) {
      toast(data.created ? `Đã tạo Nhật ký ${data.date}!` : `Đã mở Nhật ký ${data.date}`, 'ok');
      await Promise.all([refreshNotesList(), refreshGraph(), refreshAnalytics()]);
      await openNoteById(data.note.note_id);
      if (state.mode === 'graph') setWorkspaceMode('split');
    }
  });

  document.getElementById('brainRebuildBtn')?.addEventListener('click', async () => {
    const { ok, data } = await api('/api/brain/rebuild', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ scan_vault_md: true }),
    });
    if (ok && data?.ok) {
      toast(
        `Đã đồng bộ đồ thị: ${data.notes_indexed} ghi chú · ${data.note_edges} liên kết (nạp ${data.imported_vault_md} tệp .md)`,
        'ok'
      );
      await Promise.all([refreshNotesList(), refreshGraph(), refreshAnalytics()]);
    }
  });

  // Quick Capture (Inbox)
  const capInput = document.getElementById('brainQuickCaptureInput');
  const submitCapture = async () => {
    const text = (capInput?.value || '').trim();
    if (!text) return;
    const { ok, data } = await api('/api/brain/capture', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text }),
    });
    if (ok && data?.note) {
      capInput.value = '';
      toast(`Đã ghi nhanh vào Inbox: "${data.note.title}"`, 'ok');
      await Promise.all([refreshNotesList(), refreshGraph(), refreshAnalytics()]);
      await openNoteById(data.note.note_id);
    }
  };
  document.getElementById('brainQuickCaptureBtn')?.addEventListener('click', submitCapture);
  capInput?.addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter') submitCapture();
  });

  // Tìm kiếm & lọc loại ghi chú
  let searchTimer = null;
  document.getElementById('brainSearchInput')?.addEventListener('input', (ev) => {
    state.filterQuery = ev.target.value.trim();
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      refreshNotesList();
      refreshGraph();
    }, 180);
  });

  document.querySelectorAll('[data-brain-type]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const val = btn.getAttribute('data-brain-type') || '';
      if (val === 'pinned') {
        state.filterPinned = !state.filterPinned;
        state.filterType = '';
      } else {
        state.filterPinned = false;
        state.filterType = val;
      }
      document.querySelectorAll('[data-brain-type]').forEach((b) => {
        const bv = b.getAttribute('data-brain-type') || '';
        const act = bv === 'pinned' ? state.filterPinned : !state.filterPinned && state.filterType === bv;
        b.classList.toggle('active', act);
      });
      refreshNotesList();
      refreshGraph();
    });
  });

  // Bộ điều khiển đồ thị
  document.getElementById('brainToggleDocs')?.addEventListener('change', (ev) => {
    state.includeDocs = ev.target.checked;
    refreshGraph();
  });
  document.getElementById('brainToggleTags')?.addEventListener('change', (ev) => {
    state.includeTags = ev.target.checked;
    refreshGraph();
  });
  document.getElementById('brainToggleGhosts')?.addEventListener('change', (ev) => {
    state.includeUnresolved = ev.target.checked;
    refreshGraph();
  });
  document.getElementById('brainToggleSemantic')?.addEventListener('change', (ev) => {
    state.includeSemantic = ev.target.checked;
    refreshGraph();
  });
  document.getElementById('brainColorModeSel')?.addEventListener('change', (ev) => {
    state.colorMode = ev.target.value;
    if (state.mainGraph) {
      state.mainGraph.colorMode = state.colorMode;
      state.mainGraph.render();
    }
  });
  document.getElementById('brainZoomInBtn')?.addEventListener('click', () => state.mainGraph?.zoomBy(1.22));
  document.getElementById('brainZoomOutBtn')?.addEventListener('click', () => state.mainGraph?.zoomBy(0.82));
  document.getElementById('brainFitBtn')?.addEventListener('click', () => state.mainGraph?.fitView());
  document.getElementById('brainPhysicsBtn')?.addEventListener('click', (ev) => {
    if (!state.mainGraph) return;
    state.mainGraph.physicsRunning = !state.mainGraph.physicsRunning;
    ev.target.textContent = state.mainGraph.physicsRunning ? '⏸ Vật lý' : '▶ Vật lý';
    if (state.mainGraph.physicsRunning) state.mainGraph.reheat(0.5);
  });
  document.getElementById('brainExitLocalBtn')?.addEventListener('click', () => {
    state.graphMode = 'global';
    state.localCenter = '';
    refreshGraph();
  });
  document.getElementById('brainLocalDepthSel')?.addEventListener('change', (ev) => {
    state.localDepth = Number(ev.target.value || 2);
    refreshGraph();
  });
  document.getElementById('brainExpandLocalBtn')?.addEventListener('click', () => {
    const cid = state.activeNodeCtx?.node?.canonical_id;
    if (!cid) return;
    state.graphMode = 'local';
    state.localCenter = cid;
    refreshGraph();
  });

  // Trình soạn thảo Ghi chú
  const bodyEl = document.getElementById('brainNoteBody');
  bodyEl?.addEventListener('input', handleEditorInputForWikilink);
  bodyEl?.addEventListener('keydown', (ev) => {
    if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 's') {
      ev.preventDefault();
      saveActiveNote();
      return;
    }
    if (!state.acItems.length) return;
    if (ev.key === 'ArrowDown') {
      ev.preventDefault();
      state.acIdx = (state.acIdx + 1) % state.acItems.length;
      renderAutocomplete();
    } else if (ev.key === 'ArrowUp') {
      ev.preventDefault();
      state.acIdx = (state.acIdx - 1 + state.acItems.length) % state.acItems.length;
      renderAutocomplete();
    } else if (ev.key === 'Enter' || ev.key === 'Tab') {
      ev.preventDefault();
      applyAutocomplete(state.acItems[state.acIdx]);
    } else if (ev.key === 'Escape') {
      closeAutocomplete();
    }
  });
  bodyEl?.addEventListener('blur', () => setTimeout(closeAutocomplete, 160));

  document.getElementById('brainTemplateSel')?.addEventListener('change', (ev) => {
    const tid = ev.target.value;
    if (!tid) return;
    const tpl = state.templates.find((t) => t.template_id === tid);
    if (tpl && bodyEl) {
      bodyEl.value = tpl.body_md;
      const typeEl = document.getElementById('brainNoteType');
      if (typeEl) typeEl.value = tpl.note_type || 'permanent';
      updateLivePreview();
    }
    ev.target.value = '';
  });

  document.getElementById('brainNotePinBtn')?.addEventListener('click', async () => {
    if (!state.activeNote) return;
    state.activeNote.is_pinned = !state.activeNote.is_pinned;
    await saveActiveNote();
  });
  document.getElementById('brainSaveNoteBtn')?.addEventListener('click', saveActiveNote);
  document.getElementById('brainRenameNoteBtn')?.addEventListener('click', safeRenameActiveNote);
  document.getElementById('brainDeleteNoteBtn')?.addEventListener('click', deleteActiveNote);

  // Tạo Liên kết Ngữ nghĩa thủ công (Typed Link Builder)
  document.getElementById('brainAddTypedLinkBtn')?.addEventListener('click', async () => {
    const node = state.activeNodeCtx?.node;
    if (!node) {
      toast('Hãy chọn 1 ghi chú hoặc tài liệu làm nút nguồn trước.', 'warn');
      return;
    }
    const targetQuery = (document.getElementById('brainTypedTargetInput')?.value || '').trim();
    const relation = document.getElementById('brainTypedRelSel')?.value || 'references';
    if (!targetQuery) {
      toast('Nhập tên ghi chú hoặc tài liệu đích cần nối.', 'warn');
      return;
    }
    const sRes = await api(`/api/brain/search?q=${encodeURIComponent(targetQuery)}&limit=1`);
    const hit = sRes.ok && sRes.data?.results?.[0];
    if (!hit) {
      toast(`Không tìm thấy ghi chú/tài liệu khớp "${targetQuery}".`, 'warn');
      return;
    }
    const { ok, data } = await api('/api/brain/links', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        source_kind: node.kind,
        source_id: node.id,
        target_kind: hit.kind,
        target_id: hit.id,
        relation,
        context_snippet: `${node.label} —[${relation}]→ ${hit.title}`,
      }),
    });
    if (ok && data?.ok) {
      document.getElementById('brainTypedTargetInput').value = '';
      toast(`Đã nối "${node.label}" —[${RELATION_LABELS[relation] || relation}]→ "${hit.title}"`, 'ok');
      await Promise.all([refreshGraph(), refreshAnalytics(), openEntity(node.kind, node.id)]);
    } else {
      toast(data?.detail || 'Không thể tạo liên kết.', 'err');
    }
  });

  // Tìm Đường đi ngắn nhất (Shortest Path Finder)
  document.getElementById('brainFindPathBtn')?.addEventListener('click', async () => {
    const src = (document.getElementById('brainPathFrom')?.value || '').trim();
    const dst = (document.getElementById('brainPathTo')?.value || '').trim();
    const out = document.getElementById('brainPathResult');
    if (!src || !dst) {
      toast('Nhập tên nút nguồn và nút đích để tìm đường liên kết ngắn nhất.', 'warn');
      return;
    }
    const { ok, data } = await api(`/api/brain/path?from=${encodeURIComponent(src)}&to=${encodeURIComponent(dst)}`);
    if (!ok || !data?.found) {
      state.mainGraph?.clearPathHighlight();
      if (out) out.textContent = data?.message || data?.error || 'Chưa có đường nối giữa 2 nút này.';
      return;
    }
    const chain = (data.nodes || []).map((n) => n.label).join(' → ');
    if (out) out.textContent = `${data.hops} bước: ${chain}`;
    state.mainGraph?.setPathHighlight(
      (data.nodes || []).map((n) => n.id),
      data.edges || []
    );
  });

  document.getElementById('brainClearPathBtn')?.addEventListener('click', () => {
    state.mainGraph?.clearPathHighlight();
    const out = document.getElementById('brainPathResult');
    if (out) out.textContent = '';
  });

  // Sinh Bản đồ Tri thức (Auto-MOC)
  document.getElementById('brainGenMocBtn')?.addEventListener('click', async () => {
    const topic = (document.getElementById('brainMocTopicInput')?.value || '').trim() || state.filterTag || 'Tổng Hợp Tri Thức';
    const { ok, data } = await api('/api/brain/moc', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        title: `MOC — ${topic}`,
        tag: state.filterTag || '',
        topic: state.filterTag ? '' : topic,
      }),
    });
    if (ok && data?.note) {
      toast(`Đã tự động tổng hợp "${data.note.title}" (${data.note_count} ghi chú · ${data.doc_count} tài liệu)!`, 'ok');
      await Promise.all([refreshNotesList(), refreshGraph(), refreshAnalytics()]);
      await openNoteById(data.note.note_id);
      if (state.mode === 'graph') setWorkspaceMode('split');
    }
  });

  // Đồng bộ Obsidian 2 chiều (Xuất & Nhập thư mục)
  document.getElementById('brainObsExportBtn')?.addEventListener('click', async () => {
    const dir = (document.getElementById('brainObsDirInput')?.value || '').trim();
    if (!dir) {
      toast('Nhập đường dẫn thư mục Obsidian Vault đích trước khi xuất.', 'warn');
      return;
    }
    const { ok, data } = await api('/api/brain/obsidian/export', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ output_dir: dir }),
    });
    if (ok && data?.ok) toast(`Đã xuất ${data.written_count} tệp Markdown & đồ thị sang ${data.obsidian_dir}`, 'ok');
    else toast(data?.detail || 'Không thể xuất Obsidian Vault.', 'err');
  });

  document.getElementById('brainObsImportBtn')?.addEventListener('click', async () => {
    const dir = (document.getElementById('brainObsDirInput')?.value || '').trim();
    if (!dir) {
      toast('Nhập đường dẫn thư mục Obsidian Vault nguồn cần nhập.', 'warn');
      return;
    }
    const { ok, data } = await api('/api/brain/obsidian/import', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ source_dir: dir }),
    });
    if (ok && data?.ok) {
      toast(`Đã nhập ${data.imported_count} ghi chú Obsidian vào Second Brain KAS!`, 'ok');
      await Promise.all([refreshNotesList(), refreshGraph(), refreshAnalytics()]);
    } else {
      toast(data?.error || data?.detail || 'Không tìm thấy thư mục Obsidian.', 'err');
    }
  });
}

async function onOpenBrainTab() {
  if (!state.initialized) {
    state.initialized = true;
    bindSecondBrainEvents();
    setWorkspaceMode('split');
    await refreshTemplates();
  }
  await Promise.all([refreshNotesList(), refreshGraph(), refreshAnalytics()]);
  setTimeout(() => {
    state.mainGraph?.resize();
    state.miniGraph?.resize();
  }, 50);
}

async function openLocalGraphForDoc(entry) {
  if (!entry || !entry.id) return;
  if (typeof globalThis.openTab === 'function') globalThis.openTab('brain');
  await onOpenBrainTab();
  const { ok, data } = await api(`/api/brain/node?kind=doc&id=${encodeURIComponent(entry.id)}&suggest=true`);
  if (ok && data?.node) {
    state.graphMode = 'local';
    state.localCenter = data.node.canonical_id;
    state.localDepth = 2;
    state.activeNodeCtx = data;
    renderInspector(data);
    await refreshGraph();
    loadMiniLocalGraph(data.node.canonical_id);
  }
}

async function openTodayDailyNote() {
  if (typeof globalThis.openTab === 'function') globalThis.openTab('brain');
  await onOpenBrainTab();
  document.getElementById('brainDailyNoteBtn')?.click();
}

export function initKnowledgeGraphUi() {
  globalThis.KASBrain = {
    onOpen: onOpenBrainTab,
    openNoteById,
    openEntity,
    openLocalGraphForDoc,
    openTodayDailyNote,
    refreshGraph,
    refreshAnalytics,
  };
}
