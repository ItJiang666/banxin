/* 公众号排版编辑器 · 前端逻辑
   无框架、无构建。改完刷新即可。 */

const $ = (s) => document.querySelector(s);
const $$ = (s) => Array.from(document.querySelectorAll(s));

const S = {
  schema: [],
  config: null,
  global: null,
  override: null,
  slug: null,
  articles: [],
  dirty: false,
  textDirty: false,
  topic: null,
  outline: null,
  presets: [],
};

// ── 基础工具 ─────────────────────────────────────

async function api(path, opts = {}) {
  const init = { method: opts.method || 'GET' };
  if (opts.body !== undefined) {
    init.headers = { 'Content-Type': 'application/json' };
    init.body = JSON.stringify(opts.body);
  }
  const res = await fetch('/api' + path, init);
  const raw = await res.text();
  let data = null;
  try { data = raw ? JSON.parse(raw) : null; } catch { data = { detail: raw }; }
  if (!res.ok) {
    // detail 可能是字符串，也可能是 {code, msg}（导入接口用它区分错误类型）
    const d = data && data.detail;
    const msg = typeof d === 'string' ? d
      : (d && (d.msg || d.detail)) || (data && data.msg) || ('HTTP ' + res.status);
    const err = new Error(msg);
    err.code = (d && d.code) || null;
    throw err;
  }
  return data;
}

let toastTimer = null;
function toast(msg, bad = false) {
  const el = $('#toast');
  el.textContent = msg;
  el.classList.toggle('bad', !!bad);
  el.classList.add('on');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('on'), bad ? 4500 : 2200);
}

function debounce(fn, ms) {
  let t = null;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}

function esc(s) {
  return String(s ?? '').replace(/[&<>"]/g, (c) =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
}

function parseFm(text) {
  const m = /^---\s*\r?\n([\s\S]*?)\r?\n---\s*\r?\n/.exec(text || '');
  const out = {};
  if (!m) return out;
  m[1].split(/\r?\n/).forEach((line) => {
    const i = line.indexOf(':');
    if (i > 0) out[line.slice(0, i).trim()] = line.slice(i + 1).trim().replace(/^["']|["']$/g, '');
  });
  return out;
}

// ── 配置面板 ─────────────────────────────────────

function renderConfigPanel() {
  const box = $('#configPanel');
  box.innerHTML = '';
  if (!S.config) {
    box.innerHTML = `<div class="empty-block" style="margin:14px">
      <b>还没有打开文章</b>
      <small>样式是跟着文章走的。先建一篇，左侧才会出现可调的选项。</small>
      <button class="primary" id="btnMakeFirst">新建一篇文章</button>
    </div>`;
    box.querySelector('#btnMakeFirst').onclick = () => $('#btnNew').click();
    return;
  }
  S.schema.forEach((g) => {
    const section = document.createElement('section');
    section.className = 'group';
    section.innerHTML = `
      <div class="group-head"><span class="ico">${g.icon || '·'}</span><span>${esc(g.title)}</span><span class="arrow">▾</span></div>
      <div class="group-body"></div>`;
    const body = section.querySelector('.group-body');
    g.fields.filter((f) => f.type !== 'hidden')
      .forEach((f) => body.appendChild(buildField(g.group, f)));
    section.querySelector('.group-head').onclick = () => section.classList.toggle('closed');
    box.appendChild(section);
  });
}

function buildField(group, f) {
  const wrap = document.createElement('div');
  wrap.className = 'field';
  const val = S.config[group]?.[f.key];
  const id = `f_${group}_${f.key}`;

  if (f.type === 'color') {
    wrap.innerHTML = `
      <label class="lb" for="${id}">${esc(f.label)}</label>
      <div class="color-row">
        <input type="color" id="${id}" value="${esc(val)}">
        <input type="text" class="hex" value="${esc(val)}" maxlength="7">
      </div>
      ${f.hint ? `<div class="hint">${esc(f.hint)}</div>` : ''}`;
    const color = wrap.querySelector('input[type=color]');
    const hex = wrap.querySelector('.hex');
    color.oninput = () => { hex.value = color.value.toUpperCase(); setVal(group, f.key, color.value); };
    hex.onchange = () => {
      let v = hex.value.trim();
      if (!v.startsWith('#')) v = '#' + v;
      if (/^#[0-9a-fA-F]{6}$/.test(v)) { color.value = v; hex.value = v.toUpperCase(); setVal(group, f.key, v); }
      else { hex.value = (S.config[group][f.key] || '').toUpperCase(); toast('颜色格式应为 #RRGGBB', true); }
    };

  } else if (f.type === 'range') {
    const step = f.step || 1;
    const shown = step >= 1 ? val : Number(val).toFixed(2);
    wrap.innerHTML = `
      <label class="lb" for="${id}">${esc(f.label)}<span class="val" id="${id}_v">${shown}${f.unit || ''}</span></label>
      <input type="range" id="${id}" min="${f.min}" max="${f.max}" step="${step}" value="${val}">`;
    const r = wrap.querySelector('input');
    const out = wrap.querySelector('.val');
    r.oninput = () => {
      const v = step >= 1 ? parseInt(r.value, 10) : parseFloat(r.value);
      out.textContent = (step >= 1 ? v : v.toFixed(2)) + (f.unit || '');
      setVal(group, f.key, v);
    };

  } else if (f.type === 'select') {
    const opts = f.options.map(([v, t]) =>
      `<option value="${esc(v)}"${v === val ? ' selected' : ''}>${esc(t)}</option>`).join('');
    wrap.innerHTML = `<label class="lb" for="${id}">${esc(f.label)}</label>
      <select id="${id}" style="width:100%">${opts}</select>`;
    wrap.querySelector('select').onchange = (e) => setVal(group, f.key, e.target.value);

  } else if (f.type === 'cover') {
    // 封面图不是一个输入框：显示当前来源，点一下打开封面面板
    wrap.innerHTML = `
      <span class="lb">${esc(f.label)}</span>
      <button class="cover-pick" id="${id}">
        <span class="src" id="coverWidgetSrc"></span>
        <b>更换 / 生成…</b>
      </button>
      ${f.hint ? `<div class="hint">${esc(f.hint)}</div>` : ''}`;
    wrap.querySelector('button').onclick = openCoverModal;

  } else if (f.type === 'switch') {
    // 开关单独一行：轨道在左，文字紧跟其后，不要被 space-between 拉开
    wrap.innerHTML = `
      <label class="switch">
        <input type="checkbox" id="${id}"${val ? ' checked' : ''}>
        <span class="track"></span><span class="lab">${esc(f.label)}</span>
      </label>
      ${f.hint ? `<div class="hint">${esc(f.hint)}</div>` : ''}`;
    wrap.querySelector('input').onchange = (e) => setVal(group, f.key, e.target.checked);

  } else {
    // 文字输入：placeholder 只在空值时提示一次，不重复渲染 hint
    wrap.innerHTML = `
      <label class="lb" for="${id}">${esc(f.label)}</label>
      <input type="text" id="${id}" value="${esc(val)}" placeholder="${esc(f.placeholder || '')}">
      ${f.hint ? `<div class="hint">${esc(f.hint)}</div>` : ''}`;
    wrap.querySelector('input').oninput = (e) => setVal(group, f.key, e.target.value);
  }
  return wrap;
}

const previewSoon = debounce(() => updatePreview(), 260);
const coverSoon = debounce(() => updateCover(), 700);

function setVal(group, key, v) {
  S.config[group][key] = v;
  markDirty();
  previewSoon();
  coverSoon();
}

function markDirty(dirty = true) {
  S.dirty = dirty;
  const el = $('#saveState');
  if (el) { el.textContent = dirty ? '未保存' : ''; el.classList.toggle('dirty', dirty); }
}

// ── 预览 ─────────────────────────────────────────

// 兜底用的本地日期。不要用 toISOString()：它返回 UTC，
// 北京时间凌晨 0–8 点会显示成前一天。正常情况下用后端下发的 S.date。
function localDateDot(d = new Date()) {
  return `${d.getFullYear()}.${String(d.getMonth() + 1).padStart(2, '0')}.${String(d.getDate()).padStart(2, '0')}`;
}

function buildDoc(articleHtml) {
  const c = S.config;
  const meta = parseFm($('#editor').value);
  const title = meta.title || '（未填标题）';
  const author = meta.author || c.publish?.author || '';
  const date = S.date || localDateDot();
  // 没填作者时只显示日期，否则会出现「文 ｜ · 2026.12.04」这种悬空分隔符
  const metaLine = [author ? `文 ｜ ${author}` : '',
                    c.cover?.show_date === false ? '' : date]
    .filter(Boolean).join(' · ');
  const fs = c.layout?.font_size || 16;

  return `<!DOCTYPE html><html><head><meta charset="utf-8">
<style>
  *{box-sizing:border-box}
  body{margin:0;background:#fff;color:${c.colors.text};
    font:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;
    -webkit-font-smoothing:antialiased}
  .doc{padding:20px 18px 44px;font-size:${fs}px}
  .hd{font-size:22px;line-height:1.42;font-weight:700;margin-bottom:12px}
  .mt{font-size:13px;color:${c.colors.muted};padding-bottom:15px;
      border-bottom:1px solid ${c.colors.line};margin-bottom:2px}
  img{max-width:100%;cursor:pointer}
</style></head>
<body><div class="doc"><div class="hd">${esc(title)}</div>
<div class="mt">${esc(metaLine)}</div>${articleHtml}</div>
<script>
// 预览里点图片 → 通知外层打开配图面板定位到这一张。srcdoc 与外层同源。
document.addEventListener('click', function (e) {
  var im = e.target.closest && e.target.closest('img');
  if (im) parent.postMessage({ type: 'gzh-img', src: im.getAttribute('src') }, '*');
});
</script></body></html>`;
}

async function updatePreview() {
  if (!S.slug) return;
  try {
    const r = await api('/render', {
      method: 'POST',
      body: { slug: S.slug, config: S.config, text: $('#editor').value },
    });
    S.date = r.date;
    S.dateSource = r.date_source;
    S.missing = new Set(r.missing_images || []);
    $('#preview').srcdoc = buildDoc(r.html);
    renderIssues(r);
    syncCoverUI();
  } catch (e) {
    toast('预览失败：' + e.message, true);
  }
}

function renderIssues(r) {
  const c = r.counts || {};
  const rows = [];
  rows.push(`<div class="stats">
    <div class="stat"><b>${c.chars ?? 0}</b><span>正文字数</span></div>
    <div class="stat"><b>${c.images ?? 0}</b><span>配图数量</span></div>
    <div class="stat"><b>${c.p0 ?? 0}</b><span>P0 阻断</span></div>
    <div class="stat"><b>${(c.p0 || 0) + (c.p1 || 0)}</b><span>需处理</span></div>
  </div>`);
  if (!r.issues || !r.issues.length) {
    rows.push('<div class="allok">✓ 没有问题，可以直接建草稿</div>');
  } else {
    rows.push(r.issues.map((i) => `
      <div class="issue">
        <span class="lv ${i.level.toLowerCase()}">${i.level}</span>
        <div class="txt">${esc(i.msg)}${i.hint ? `<em>${esc(i.hint)}</em>` : ''}</div>
      </div>`).join(''));
  }
  $('#tab-issues').innerHTML = rows.join('');
}

async function updateCover() {
  if (!S.slug) return;
  const spin = $('#coverSpin');
  spin.classList.add('on');
  try {
    // 带上编辑器里的文本：改了标题还没保存，封面也按新标题出
    const r = await api('/cover', { method: 'POST',
      body: { slug: S.slug, config: S.config, text: $('#editor').value } });
    $('#coverImg').src = r.data_url;
    const cv = $('#cvImg');
    if (cv) cv.src = r.data_url;
  } catch (e) {
    toast('封面生成失败：' + e.message, true);
  } finally {
    spin.classList.remove('on');
  }
}

// ── 文章 ─────────────────────────────────────────

function fillArticleSelect() {
  const sel = $('#articleSel');
  sel.innerHTML = S.articles.map((a) =>
    `<option value="${esc(a.slug)}">${esc(a.title)}</option>`).join('');
  if (S.slug) sel.value = S.slug;
}

async function loadArticles(keepSlug) {
  const r = await api('/articles');
  S.articles = r.items || [];
  fillArticleSelect();
  if (!S.slug || !keepSlug) {
    if (S.articles.length) await openArticle(S.articles[0].slug);
  }
}

// 第一次打开或稿件被清空时用：建一篇空稿并打开，界面才有可操作的对象
async function createFirstArticle() {
  try {
    const r = await api('/articles', { method: 'POST', body: { title: '第一篇' } });
    await loadArticles(true);
    await openArticle(r.slug);
    toast('已建好第一篇，从左侧调样式开始');
  } catch (e) {
    toast('创建第一篇失败：' + e.message, true);
  }
}

async function openArticle(slug) {
  S.slug = slug;
  $('#articleSel').value = slug;
  const art = await api('/articles/' + encodeURIComponent(slug));
  $('#editor').value = art.text;
  S.textDirty = false;
  S.dirty = false;
  pending = []; picked = new Set(); aiResult = null;
  cvPromptCache = { key: '', prompt: '' };
  markDirty(false);
  await reloadConfig();
  updatePreview();
  updateCover();
}

async function reloadConfig() {
  const r = await api('/config?slug=' + encodeURIComponent(S.slug || ''));
  S.global = r.global;
  S.override = r.override;
  S.config = r.merged;
  renderConfigPanel();
  const radio = document.querySelector(`input[name=scope][value="${r.has_override ? 'article' : 'global'}"]`);
  if (radio) radio.checked = true;
}

// ── 保存 / 模板 / 导入导出 ────────────────────────

function scopeOf() {
  return document.querySelector('input[name=scope]:checked')?.value || 'global';
}

async function saveAll() {
  try {
    const scope = scopeOf();
    await api('/config', { method: 'POST', body: { scope, slug: S.slug, config: S.config } });
    if (S.textDirty) {
      await api('/articles/' + encodeURIComponent(S.slug), {
        method: 'PUT', body: { text: $('#editor').value },
      });
      S.textDirty = false;
    }
    await reloadConfig();
    await loadArticles(true);
    markDirty(false);
    toast(scope === 'global' ? '已保存为全局默认' : '已保存为本篇样式');
  } catch (e) {
    toast('保存失败：' + e.message, true);
  }
}

const HEADING_LABEL = { bar: '竖线', bold: '加粗', number: '编号', underline: '下划线' };
const COVER_LABEL = { 'left-bar': '左竖线', center: '居中', 'bottom-band': '底部色带' };

function tplPreview(p) {
  // 用真实的小标题样式做示意，四套版式一眼能分开
  const base = `font-size:11px;font-weight:700;line-height:1.5;color:${p.text};`;
  let head;
  if (p.heading_style === 'bar') {
    head = `<div style="${base}border-left:3px solid ${p.accent};padding-left:6px">标题样式</div>`;
  } else if (p.heading_style === 'underline') {
    head = `<div style="${base}border-bottom:2px solid ${p.accent};padding-bottom:3px">标题样式</div>`;
  } else if (p.heading_style === 'number') {
    head = `<div style="${base}"><span style="color:${p.accent}">01</span>`
      + `<span style="color:${p.accent};opacity:.4;margin:0 3px">|</span>标题样式</div>`;
  } else {
    head = `<div style="${base}">标题样式</div>`;
  }
  const q = p.quote_style || 'bar';
  let quote;
  if (q === 'box') {
    quote = `<div class="tq" style="background:${p.tint};box-shadow:inset 0 0 0 1px ${p.tint && 'rgba(0,0,0,.10)'}"></div>`;
  } else if (q === 'plain') {
    quote = `<div class="tq" style="border-left:2px solid ${p.accent};opacity:.55"></div>`;
  } else {
    quote = `<div class="tq" style="background:${p.tint};border-left:3px solid ${p.accent}"></div>`;
  }
  const ind = p.para_indent ? 'margin-left:12px;' : '';
  return `<div class="tpl-prev" style="background:${p.bg || '#fafafa'}">
    <div class="tpl-page">
      ${head}
      <div class="tl" style="background:${p.text};opacity:.32;${ind}"></div>
      <div class="tl" style="background:${p.text};opacity:.18;width:72%"></div>
      ${quote}
      <div class="tl" style="background:${p.text};opacity:.18;width:88%"></div>
    </div>
    <div class="tpl-chips">
      <i style="background:${p.accent}"></i>
      <i style="background:${p.tint};box-shadow:inset 0 0 0 1px rgba(0,0,0,.07)"></i>
      <i style="background:${p.text}"></i>
    </div>
  </div>`;
}

const CATS = ['极简', '商务', '资讯', '生活'];
const QUOTE_LABEL = { bar: '竖线引用', box: '方框引用', plain: '细线引用' };
let tplCat = '全部';

function tplFeatures(p) {
  const f = [HEADING_LABEL[p.heading_style] || '', COVER_LABEL[p.cover_template] || ''];
  if (p.para_indent) f.push('首行缩进');
  if (p.text_align === 'justify') f.push('两端对齐');
  if (p.lead_block === false) f.push('无导语块');
  f.push(QUOTE_LABEL[p.quote_style] || '');
  return f.filter(Boolean).join(' · ');
}

function renderTplGrid() {
  const list = S.presets.filter((p) => tplCat === '全部' || p.cat === tplCat);
  $('#tplGrid').innerHTML = list.map((p) => `
    <div class="tpl" data-name="${esc(p.id)}">
      ${tplPreview(p)}
      <div class="tpl-meta">
        <span class="cat">${esc(p.cat || '我的')}</span>
        <b>${esc(p.name)}</b>
        <span>${esc(p.desc || '')}<br><span class="feat">${esc(tplFeatures(p))}</span></span>
      </div>
    </div>`).join('');
  $$('#tplGrid .tpl').forEach((el) => {
    el.onclick = async () => {
      try {
        if (!S.slug) return toast('先打开一篇文章，再套用模板', true);
        const p = await api('/presets/' + encodeURIComponent(el.dataset.name));
        // 封面图（自定义 / AI 背景）属于这一篇文章，换模板不该把它冲掉
        const keep = {
          custom: S.config?.cover?.custom_image || '',
          bg: S.config?.cover?.bg_image || '',
        };
        S.config = p.config;
        S.config.cover.custom_image = keep.custom;
        S.config.cover.bg_image = keep.bg;
        $$('#tplGrid .tpl').forEach((x) => x.classList.remove('on'));
        el.classList.add('on');
        renderConfigPanel();
        markDirty();
        updatePreview();
        updateCover();
        syncCoverUI();
        toast('已套用：' + p.name);
      } catch (e) { toast(e.message, true); }
    };
  });
}

async function openTemplateModal() {
  const r = await api('/presets');
  S.presets = r.items || [];
  const cats = ['全部', ...CATS.filter((c) => S.presets.some((p) => p.cat === c))];
  if (!S.presets.some((p) => p.cat === tplCat) && tplCat !== '全部') tplCat = '全部';
  $('#tplCats').innerHTML = cats.map((c) =>
    `<button data-cat="${esc(c)}"${c === tplCat ? ' class="on"' : ''}>${esc(c)}</button>`).join('');
  $$('#tplCats button').forEach((b) => {
    b.onclick = () => { tplCat = b.dataset.cat; openTemplateModal(); };
  });
  renderTplGrid();

  $('#templateModal').classList.remove('hidden');
}

async function savePreset() {
  const name = prompt('给这套样式起个名字：', '我的模板');
  if (!name) return;
  try {
    await api('/presets', { method: 'POST', body: { name, config: S.config } });
    toast('已保存为模板');
    openTemplateModal();
  } catch (e) { toast('保存失败：' + e.message, true); }
}

function exportConfig() {
  const blob = new Blob([JSON.stringify(S.config, null, 2)], { type: 'application/json' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `style-${S.slug || 'default'}.json`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 3000);
}

// ── 生成向导 ─────────────────────────────────────

// 抽屉有两种模式：
//   split 分屏 —— 占住编辑区，手机预览留在上方，生成时能直接校对
//   full  全屏 —— 盖住整个中栏，编辑长大纲时更宽敞
let genMode = 'split';

function setGenMode(mode) {
  genMode = mode;
  const d = $('#genDrawer');
  d.classList.toggle('split', mode === 'split');
  d.classList.toggle('full', mode === 'full');
  $('#btnGenMode').textContent = mode === 'split' ? '⤢ 全屏编辑' : '⤡ 分屏预览';
}

function openGen(mode = 'split') {
  setGenMode(mode);
  $('#genDrawer').classList.remove('hidden');
  $('#centerCol').classList.add('gen-open');
  $('#genTopic').focus();
}

function closeGen() {
  $('#genDrawer').classList.add('hidden');
  $('#centerCol').classList.remove('gen-open');
}

function genInputs() {
  return {
    topic: $('#genTopic').value.trim(),
    audience: $('#genAudience').value.trim() || '公众号读者',
    words: parseInt($('#genWords').value, 10) || 2200,
    tone: $('#genTone').value.trim(),
  };
}

async function genTopics() {
  const p = genInputs();
  if (!p.topic) return toast('先填一个方向', true);
  const btn = $('#btnTopics');
  btn.disabled = true; btn.textContent = '生成中…';
  try {
    const r = await api('/gen/topics', { method: 'POST', body: p });
    const items = r.items || [];
    if (!items.length) throw new Error('没有返回选题');
    $('#stepTopics').hidden = false;
    $('#topicList').innerHTML = items.map((t, i) => `
      <div class="topic" data-i="${i}">
        <b>${esc(t.title)}</b>
        <span>${esc(t.angle || '')}</span>
        ${t.value ? `<span>→ ${esc(t.value)}</span>` : ''}
      </div>`).join('');
    $$('#topicList .topic').forEach((el) => {
      el.onclick = () => {
        $$('#topicList .topic').forEach((x) => x.classList.remove('sel'));
        el.classList.add('sel');
        S.topic = items[+el.dataset.i];
        $('#btnOutline').disabled = false;
      };
    });
    S.topic = items[0];
    $$('#topicList .topic')[0].classList.add('sel');
    $('#btnOutline').disabled = false;
  } catch (e) {
    toast(e.message, true);
  } finally {
    btn.disabled = false; btn.textContent = '① 出选题';
  }
}

async function genOutline() {
  if (!S.topic) return toast('先选一个选题', true);
  const p = genInputs();
  const btn = $('#btnOutline');
  btn.disabled = true; btn.textContent = '生成中…';
  try {
    const r = await api('/gen/outline', {
      method: 'POST',
      body: { title: S.topic.title, angle: S.topic.angle, audience: p.audience, words: p.words },
    });
    S.outline = r.outline;
    $('#stepOutline').hidden = false;
    renderOutline();
    $('#stepOutline').scrollIntoView({ behavior: 'smooth', block: 'start' });
  } catch (e) {
    toast(e.message, true);
  } finally {
    btn.disabled = false; btn.textContent = '② 出大纲';
  }
}

// 文本框随内容自动撑高，不在框内出现滚动条
function autoGrow(el) {
  if (!el) return;
  el.style.height = 'auto';
  el.style.height = Math.max(84, el.scrollHeight) + 'px';
}

function renderOutline() {
  const o = S.outline || {};
  const secs = (o.sections || []).map((s, i) => `
    <div class="sec" data-i="${i}">
      <div class="sec-top">
        <span class="n">${i + 1}</span>
        <input type="text" class="h2" value="${esc(s.h2 || '')}" placeholder="小标题">
        <input type="number" class="w" value="${s.words || 400}" step="50" title="本节字数">
        <button class="del" title="删除这一节">✕</button>
      </div>
      <textarea class="pts" placeholder="每行一个要点">${esc((s.points || []).join('\n'))}</textarea>
    </div>`).join('');

  $('#outlineBox').innerHTML = `
    <div class="ol-meta">
      <div class="field"><label class="lb" for="olTitle">标题</label>
        <input type="text" id="olTitle" value="${esc(o.title || '')}"></div>
      <div class="field"><label class="lb" for="olLead">导语</label>
        <input type="text" id="olLead" value="${esc(o.lead || '')}"></div>
      <div class="field"><label class="lb" for="olDigest">摘要</label>
        <input type="text" id="olDigest" value="${esc(o.digest || '')}"></div>
    </div>${secs}`;

  $$('#outlineBox .sec').forEach((el) => {
    const i = +el.dataset.i;
    el.querySelector('.h2').oninput = (e) => { S.outline.sections[i].h2 = e.target.value; };
    el.querySelector('.w').oninput = (e) => {
      S.outline.sections[i].words = parseInt(e.target.value, 10) || 400;
    };
    el.querySelector('.pts').oninput = (e) => {
      S.outline.sections[i].points = e.target.value.split('\n')
        .map((x) => x.trim()).filter(Boolean);
      autoGrow(e.target);
    };
    el.querySelector('.del').onclick = () => {
      S.outline.sections.splice(i, 1);
      renderOutline();
    };
    autoGrow(el.querySelector('.pts'));
  });

  ['olTitle', 'olLead', 'olDigest'].forEach((id) => {
    const map = { olTitle: 'title', olLead: 'lead', olDigest: 'digest' };
    const el = $('#' + id);
    if (el) el.oninput = (e) => { S.outline[map[id]] = e.target.value; };
  });
}

function addSection() {
  if (!S.outline) return;
  S.outline.sections = S.outline.sections || [];
  S.outline.sections.push({ h2: '', points: [], words: 400 });
  renderOutline();
}

async function genDraft() {
  if (!S.outline) return toast('先出大纲', true);
  S.outline.title = $('#olTitle')?.value ?? S.outline.title;
  S.outline.lead = $('#olLead')?.value ?? S.outline.lead;
  S.outline.digest = $('#olDigest')?.value ?? S.outline.digest;

  const cur = parseFm($('#editor').value);
  const btn = $('#btnGenDraft');
  const prog = $('#genProgress');
  btn.disabled = true; btn.textContent = '生成中…';
  prog.classList.remove('hidden');
  prog.querySelector('span').textContent = '正在生成…';

  const p = genInputs();
  let body = '';
  const fm = `---\ntitle: ${S.outline.title || ''}\nlead: ${S.outline.lead || ''}\ndigest: ${S.outline.digest || ''}\nauthor: ${cur.author || ''}\n---\n\n`;

  try {
    const res = await fetch('/api/gen/draft', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ outline: S.outline, audience: p.audience, tone: p.tone }),
    });
    if (!res.ok) {
      const t = await res.text();
      let msg = t;
      try { msg = JSON.parse(t).detail; } catch {}
      throw new Error(msg);
    }
    const reader = res.body.getReader();
    const dec = new TextDecoder('utf-8');
    let buf = '';
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf('\n\n')) >= 0) {
        const chunk = buf.slice(0, idx);
        buf = buf.slice(idx + 2);
        if (!chunk.startsWith('data: ')) continue;
        const payload = chunk.slice(6).trim();
        if (payload === '[DONE]') { buf = ''; break; }
        try {
          const o = JSON.parse(payload);
          if (o.error) throw new Error(o.error);
          if (o.delta) {
            body += o.delta;
            $('#editor').value = fm + body;
            prog.querySelector('span').textContent = `已生成 ${body.length} 字…`;
            previewSoon();
          }
        } catch (err) {
          if (err instanceof SyntaxError) continue;
          throw err;
        }
      }
    }
    $('#editor').value = fm + body;
    S.textDirty = true;
    markDirty();
    if (genMode === 'full') setGenMode('split');
    updatePreview();
    prog.querySelector('span').textContent = `完成，共 ${body.length} 字。预览在上方，确认后点「完成，回到预览」`;
    setTimeout(() => prog.classList.add('hidden'), 1800);
    toast('正文已写入编辑器，记得保存');
  } catch (e) {
    toast('生成失败：' + e.message, true);
    prog.classList.add('hidden');
  } finally {
    btn.disabled = false; btn.textContent = '③ 生成正文';
  }
}

// ── 配图与封面 ─────────────────────────────────────────────
//
// 三种"还没落定"的中间状态，各有各的归属：
//   pending   上传了但还没插入正文的图
//   picked    图库里勾选的
//   aiResult  AI 生成了但还没插入正文的图（关闭弹窗时若仍未使用则删掉，不留垃圾）

let imgTab = 'current';
let pending = [];
let picked = new Set();
let aiResult = null;
let lastSel = 0;          // 打开弹窗时光标的位置，插入以此为准
let imgVer = Date.now();  // 缩略图缓存版本：上传/替换后强制刷新
let cvBusy = false;
let cvPromptCache = { key: '', prompt: '' };

const IMG_ONE = /^!\[([^\]]*)\]\(\s*([^)\s]+)\s*(?:"[^"]*")?\s*\)$/;
const IMG_ANY = /!\[([^\]]*)\]\(\s*([^)\s]+)\s*(?:"[^"]*")?\s*\)/;

function baseName(src) { return String(src || '').split('/').pop().split('?')[0]; }
function imgVerUrl(url) { return `${url}?v=${imgVer}`; }
function slugApi(path) { return `/articles/${encodeURIComponent(S.slug)}${path}`; }

// 正文里的图片：按出现顺序，带"它在哪一段"的上下文
function scanImages() {
  const lines = $('#editor').value.split('\n');
  const out = [];
  let heading = '（正文开头）';
  let prev = '';
  lines.forEach((line, i) => {
    const t = line.trim();
    const m = IMG_ONE.exec(t);
    if (m) {
      out.push({ line: i, col: line.indexOf('!['), caption: m[1], src: m[2],
                 heading, prev: prev.slice(0, 36) });
      return;
    }
    if (/^#{1,6}\s+\S/.test(t)) { heading = t.replace(/^#+\s+/, ''); prev = ''; }
    else if (t) { prev = t.replace(/[*`>#|\-]/g, '').replace(/\[([^\]]*)\]\([^)]*\)/g, '$1').trim(); }
  });
  return out;
}

function afterEditorChange() {
  S.textDirty = true;
  markDirty();
  previewSoon();
  if (!$('#imageModal').classList.contains('hidden')) renderCurrent();
}

// 改"某一行里那一张图"的图注或地址，不动别的
function patchImage(item, { caption, src }) {
  const el = $('#editor');
  const lines = el.value.split('\n');
  const line = lines[item.line] || '';
  const head = line.slice(0, item.col);
  const m = IMG_ANY.exec(line.slice(item.col));
  if (!m) return toast('这一行已经变了，请刷新后重试', true);
  const cap = caption === undefined ? m[1] : String(caption).replace(/[[\]]/g, '');
  const s = src === undefined ? m[2] : src;
  lines[item.line] = head + `![${cap}](${s})` + line.slice(item.col + m[0].length);
  const pos = lines.slice(0, item.line).reduce((n, l) => n + l.length + 1, 0);
  el.value = lines.join('\n');
  el.selectionStart = el.selectionEnd = pos + lines[item.line].length;
  afterEditorChange();
}

function removeImage(item) {
  const el = $('#editor');
  const lines = el.value.split('\n');
  lines.splice(item.line, 1);
  // 删掉图以后常常留下连续两个空行，顺手收掉一个
  if (lines[item.line] === '' && lines[item.line - 1] === '') lines.splice(item.line, 1);
  el.value = lines.join('\n');
  const pos = lines.slice(0, Math.max(0, item.line - 1)).reduce((n, l) => n + l.length + 1, 0);
  el.selectionStart = el.selectionEnd = pos;
  afterEditorChange();
}

// 这张图正在被哪里用到？删文件之前要知道
function imageUsages(name) {
  const uses = [];
  const safe = name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  // 后面必须紧跟结尾、右括号、空白或引号，否则 fig-a.png 会匹配到 fig-a.png2
  if (new RegExp(`images/${safe}(?=$|[)\\s"'])`).test($('#editor').value)) uses.push('正文');
  const c = (S.config && S.config.cover) || {};
  if (baseName(c.custom_image) === name && name) uses.push('封面');
  if (baseName(c.bg_image) === name && name) uses.push('封面背景');
  return uses;
}

async function deleteImageFile(name, { force = false } = {}) {
  // 两道关：
  //   1. 前端查编辑器——刚插入还没保存的引用，后端读磁盘是看不到的；
  //   2. 后端查磁盘与封面配置——防别的标签页、防前端判断再次写错。
  if (!force) {
    const local = imageUsages(name);
    if (local.length) {
      const tip = `这张图正被${local.join('和')}使用${local.includes('正文') ? '（正文可能还没保存）' : ''}。`
        + '删除后对应位置会变成缺图，确定删除？';
      if (!confirm(tip)) return false;
      return deleteImageFile(name, { force: true });
    }
  }
  try {
    await api(slugApi('/images/' + encodeURIComponent(name)) + (force ? '?force=1' : ''),
      { method: 'DELETE' });
    imgVer = Date.now();
    return true;
  } catch (e) {
    if (force || !/正在用作/.test(e.message)) { toast(e.message, true); return false; }
    if (!confirm(`${e.message}。删除后对应位置会变成缺图，确定删除？`)) return false;
    return deleteImageFile(name, { force: true });
  }
}

async function deleteIfUnused(name) {
  return name && !imageUsages(name).length ? deleteImageFile(name) : false;
}

async function readAsDataUrl(file) {
  return new Promise((res, rej) => {
    const fr = new FileReader();
    fr.onload = () => res(fr.result);
    fr.onerror = () => rej(new Error('读取文件失败'));
    fr.readAsDataURL(file);
  });
}

async function uploadOne(file) {
  if (!file.type.startsWith('image/')) throw new Error(`${file.name} 不是图片`);
  const dataUrl = await readAsDataUrl(file);
  const r = await api(slugApi('/images'), { method: 'POST', body: { name: file.name, data_url: dataUrl } });
  imgVer = Date.now();
  return r;
}

// ── 弹窗骨架 ──

async function openImageModal(tab = 'current', focusSrc) {
  if (!S.slug) return toast('先打开一篇文章', true);
  lastSel = $('#editor').selectionStart || 0;
  $('#imageModal').classList.remove('hidden');
  switchImgTab(tab, focusSrc);
}

function switchImgTab(tab, focusSrc) {
  imgTab = tab;
  $$('#imageModal .subtabs button').forEach((b) => b.classList.toggle('on', b.dataset.itab === tab));
  ['current', 'upload', 'library', 'ai'].forEach((k) =>
    $('#itab-' + k).classList.toggle('hidden', k !== tab));
  if (tab === 'current') renderCurrent(focusSrc);
  if (tab === 'library') loadLibrary();
  if (tab === 'upload') renderPending();
}

// ── 正文配图 ──

function thumbSrc(it) {
  const name = baseName(it.src);
  if (/^https?:\/\//.test(it.src)) return it.src;
  if (S.missing && S.missing.has(it.src)) return `/media/_placeholder/${name.replace(/\.[^.]+$/, '')}.png`;
  return imgVerUrl(`/media/${encodeURIComponent(S.slug)}/${it.src.split('/').map(encodeURIComponent).join('/')}`);
}

function renderCurrent(focusSrc) {
  const box = $('#curList');
  const items = scanImages();
  if (!items.length) {
    box.innerHTML = `<div class="empty-block">
      <b>正文里还没有配图</b>
      <small>一般每 600 字左右配一张。可以上传、从图库选，或让 AI 按段落内容生成。</small>
      <div class="row center">
        <button class="ghost" data-go="upload">本地上传</button>
        <button class="ghost" data-go="library">从图库选</button>
        <button class="primary" data-go="ai">AI 生图</button>
      </div></div>`;
    $$('#curList [data-go]').forEach((b) => { b.onclick = () => switchImgTab(b.dataset.go); });
    return;
  }
  const miss = (it) => S.missing && S.missing.has(it.src) && !/^https?:\/\//.test(it.src);
  const ext = (it) => /^https?:\/\//.test(it.src);
  box.innerHTML = `<p class="list-head">共 ${items.length} 张 · 按在正文里出现的顺序</p>` +
    items.map((it, i) => {
      const isMiss = miss(it);
      return `<div class="cur-item${isMiss ? ' miss' : ''}" data-i="${i}">
      <div class="cur-thumb" data-act="locate" title="在编辑器中定位这一行">
        ${isMiss ? '<span class="ph">缺图</span>' : `<img src="${esc(thumbSrc(it))}" alt="">`}
      </div>
      <div class="cur-main">
        <div class="cur-cap"><span class="n">图 ${i + 1}</span>
          <input class="capin" value="${esc(it.caption)}" placeholder="图注（可留空）"></div>
        <div class="cur-ctx" title="${esc(it.prev)}">位于「${esc(it.heading)}」${it.prev ? ` · 接在「${esc(it.prev)}」之后` : ' · 本节开头'}</div>
        ${isMiss ? '<div class="cur-warn">文件不存在：预览里是占位图，发布前必须补上</div>' : ''}
        ${ext(it) ? '<div class="cur-warn">外链图片：微信可能屏蔽，建议下载后上传</div>' : ''}
        <div class="cur-acts">
          <button class="mini" data-act="replace">替换</button>
          ${isMiss ? '<button class="mini" data-act="fix">上传补图</button>' : ''}
          <button class="mini" data-act="locate">定位</button>
          <button class="mini danger" data-act="remove">移除</button>
        </div>
        <div class="cur-picker hidden"></div>
      </div></div>`;
    }).join('');

  const focusIdx = focusSrc ? items.findIndex((it) => it.src === focusSrc || baseName(it.src) === baseName(focusSrc)) : -1;
  if (focusIdx >= 0) {
    const el = box.children[focusIdx + 1];
    el.classList.add('focus');
    el.scrollIntoView({ block: 'center', behavior: 'smooth' });
  }

  box.querySelectorAll('.cur-item').forEach((el) => {
    const i = +el.dataset.i;
    const it = items[i];
    const picker = el.querySelector('.cur-picker');
    el.querySelector('.capin').onchange = (e) => {
      const v = e.target.value.trim();
      if (v === it.caption) return;
      patchImage(it, { caption: v });
      toast('图注已更新');
    };
    el.querySelectorAll('[data-act]').forEach((b) => {
      b.onclick = async (e) => {
        const act = b.dataset.act;
        if (act === 'locate') { locateLine(it.line); return; }
        if (act === 'remove') {
          if (!confirm('从正文移除这张图？图片文件会留在图库里。')) return;
          removeImage(it);
          toast('已移除');
          return;
        }
        if (act === 'fix') { pickFileToReplace(it); return; }
        if (act === 'replace') {
          if (!picker.classList.contains('hidden')) { picker.classList.add('hidden'); return; }
          picker.classList.remove('hidden');
          picker.innerHTML = '<p class="empty">读取图库…</p>';
          await renderPicker(it, picker);
        }
      };
    });
  });
}

async function renderPicker(it, el) {
  let list = [];
  try {
    const r = await api(slugApi('/images'));
    list = (r.items || []).filter((x) => `images/${x.name}` !== it.src);
  } catch (e) {
    el.innerHTML = `<p class="empty">读取失败：${esc(e.message)}</p>`;
    return;
  }
  el.innerHTML = `
    <div class="pick-head"><span>选一张替换掉「${esc(it.caption || baseName(it.src))}」</span>
      <label class="filebtn">上传新图替换<input type="file" hidden accept="image/*"></label></div>
    ${list.length ? `<div class="img-grid small">${list.map((x) => `
      <div class="img-item" data-name="${esc(x.name)}">
        <img src="${imgVerUrl(x.url)}" alt="" loading="lazy">
        <div class="nm">${esc(x.name)} · ${x.kb}KB</div>
      </div>`).join('')}</div>`
      : '<p class="empty">图库是空的，点右上角上传一张</p>'}`;
  el.querySelector('input[type=file]').onchange = (e) => {
    if (e.target.files[0]) pickFileToReplace(it, e.target.files[0]);
    e.target.value = '';
  };
  el.querySelectorAll('.img-item').forEach((card) => {
    card.onclick = () => {
      patchImage(it, { src: `images/${card.dataset.name}` });
      toast('已替换，图注保留');
    };
  });
}

function pickFileToReplace(it, file) {
  const run = async (f) => {
    try {
      const r = await uploadOne(f);
      patchImage(it, { src: `images/${r.name}` });
      toast('已替换，图注保留');
    } catch (e) { toast(e.message, true); }
  };
  if (file) return run(file);
  const inp = document.createElement('input');
  inp.type = 'file'; inp.accept = 'image/*';
  inp.onchange = () => { if (inp.files[0]) run(inp.files[0]); };
  inp.click();
}

function locateLine(n) {
  const el = $('#editor');
  const lines = el.value.split('\n');
  const pos = lines.slice(0, n).reduce((a, l) => a + l.length + 1, 0);
  el.focus();
  el.setSelectionRange(pos, pos + (lines[n] || '').length);
}

// ── 本地上传：先预览，再插入 ──

function renderPending() {
  const box = $('#upPending');
  if (!pending.length) { box.innerHTML = ''; return; }
  box.innerHTML = `<p class="list-head">已上传 ${pending.length} 张，填好图注后插入正文</p>
    <div class="pend-grid">${pending.map((p, i) => `
      <div class="pend" data-i="${i}">
        <img src="${imgVerUrl(p.url)}" alt="">
        <div class="nm">${esc(p.name)} · ${p.kb}KB</div>
        <input class="pcap" placeholder="图注（可留空）">
        <div class="row">
          <button class="primary" data-act="ins">插入正文</button>
          <button class="mini" data-act="del">丢弃</button>
        </div>
      </div>`).join('')}</div>
    <div class="pending-bar"><button class="primary" id="btnInsAll">全部插入正文</button>
      <span class="tip">插在光标所在位置；多张时图注自动编号</span></div>`;
  box.querySelectorAll('.pend').forEach((el) => {
    const i = +el.dataset.i;
    const cap = () => el.querySelector('.pcap').value.trim();
    el.querySelector('[data-act=ins]').onclick = () => { insertImage(pending[i].name, cap()); pending.splice(i, 1); renderPending(); };
    el.querySelector('[data-act=del]').onclick = async () => {
      if (await deleteIfUnused(pending[i].name)) { pending.splice(i, 1); renderPending(); }
    };
  });
  const all = box.querySelector('#btnInsAll');
  if (all) all.onclick = () => {
    const caps = pending.map((_, i) => box.querySelectorAll('.pcap')[i].value.trim());
    const n0 = scanImages().length;
    pending.forEach((p, i) => insertImage(p.name, caps[i] || `图 ${n0 + i + 1}`));
    pending = [];
    renderPending();
  };
}

async function uploadFiles(files) {
  if (!files || !files.length) return;
  if (!S.slug) return toast('先打开一篇文章', true);
  for (const f of files) {
    try {
      const r = await uploadOne(f);
      pending.push(r);
    } catch (e) {
      toast(`上传 ${f.name} 失败：${e.message}`, true);
    }
  }
  renderPending();
}

function insertImage(name, caption) {
  const md = `\n![${caption || ''}](images/${name})\n`;
  insertAtCursor($('#editor'), md);
  afterEditorChange();
  toast('已插入 ' + name);
}

// ── 图库：勾选后统一插入 ──

async function loadLibrary() {
  const box = $('#imgGrid');
  box.innerHTML = '<p class="empty">读取中…</p>';
  let items = [];
  try {
    const r = await api(slugApi('/images'));
    items = r.items || [];
  } catch (e) {
    box.innerHTML = `<p class="empty">读取失败：${esc(e.message)}</p>`;
    return;
  }
  picked = new Set([...picked].filter((n) => items.some((x) => x.name === n)));
  if (!items.length) {
    box.innerHTML = '<p class="empty">图库是空的。切到「本地上传」传一张，或用「AI 生图」。</p>';
    return;
  }
  box.innerHTML = items.map((it) => {
    const uses = imageUsages(it.name);
    return `<div class="img-item${picked.has(it.name) ? ' sel' : ''}" data-name="${esc(it.name)}">
      <img src="${imgVerUrl(it.url)}" alt="" loading="lazy">
      <div class="nm" title="${esc(it.name)}">${esc(it.name)} · ${it.kb}KB</div>
      ${uses.length ? `<span class="used">${uses.join(' · ')}</span>` : ''}
      <button class="rm" data-rm="${esc(it.name)}" title="删除">✕</button>
      <span class="tick">✓</span></div>`;
  }).join('');
  box.querySelectorAll('.img-item').forEach((el) => {
    el.onclick = (e) => {
      if (e.target.closest('.rm')) return;
      const n = el.dataset.name;
      if (picked.has(n)) picked.delete(n); else picked.add(n);
      el.classList.toggle('sel', picked.has(n));
      syncPickBar();
    };
  });
  box.querySelectorAll('.rm').forEach((b) => {
    b.onclick = async (e) => {
      e.stopPropagation();
      if (await deleteImageFile(b.dataset.rm)) loadLibrary();
    };
  });
  syncPickBar();
}

function syncPickBar() {
  const bar = $('#pickBar');
  bar.classList.toggle('hidden', !picked.size);
  const names = [...picked];
  const btn = $('#btnPickInsert');
  btn.textContent = picked.size > 1 ? `插入正文（${picked.size} 张）` : '插入正文';
  btn.onclick = () => {
    const cap = $('#pickCap').value.trim();
    const n0 = scanImages().length;
    names.forEach((n, i) => insertImage(n, picked.size > 1 ? `图 ${n0 + i + 1}` : cap));
    picked = new Set();
    $('#pickCap').value = '';
    $('#imageModal').classList.add('hidden');
  };
}

// ── AI 生图（正文插图） ──

function metaOf() { return parseFm($('#editor').value); }

function contextNearCursor() {
  const t = $('#editor').value;
  const s = Math.min(lastSel, t.length);
  return { before: t.slice(Math.max(0, s - 380), s), after: t.slice(s, s + 160) };
}

async function suggestInlinePrompt() {
  const btn = $('#btnAiSuggest');
  const hint = $('#aiHint');
  btn.disabled = true; btn.textContent = '正在构思…';
  try {
    const m = metaOf();
    const ctx = contextNearCursor();
    const r = await api('/gen/prompt', { method: 'POST', body: {
      kind: 'inline', title: m.title || '', digest: m.digest || '',
      context: `${ctx.before}〔光标在这里〕${ctx.after}`,
      accent: (S.config.colors && S.config.colors.accent) || '' } });
    $('#aiPrompt').value = r.prompt;
    aiSuggestedCaption = r.caption || '';
    hint.textContent = r.source === 'llm'
      ? '已按光标所在段落写好描述，可以再改。'
      : `模型不可用，先用模板描述顶着（${r.note || '未配置'}）。可到「设置 → 大模型」配置。`;
    hint.classList.toggle('warn', r.source !== 'llm');
  } catch (e) {
    hint.textContent = '写描述失败：' + e.message; hint.classList.add('warn');
  } finally {
    btn.disabled = false; btn.textContent = '✧ 按这段内容写描述';
  }
}
let aiSuggestedCaption = '';

function renderAiResult() {
  const box = $('#aiResult');
  if (!aiResult) { box.innerHTML = ''; return; }
  const r = aiResult;
  box.innerHTML = `
    <img src="${imgVerUrl(r.url)}" alt="">
    <div class="field"><label class="lb" for="aiCap">图注</label>
      <input id="aiCap" value="${esc(r.caption || '')}" placeholder="图注（可留空）"></div>
    <div class="acts">
      <button class="primary" id="btnUseImg">插入正文</button>
      <button class="ghost" id="btnRetryImg">重新生成</button>
      <button class="ghost" id="btnDropImg">丢弃</button>
    </div>
    <p class="tip">不满意就「重新生成」，会自动删掉这张没用的。</p>`;
  box.querySelector('#aiCap').oninput = (e) => { aiResult.caption = e.target.value; };
  box.querySelector('#btnUseImg').onclick = () => {
    aiResult.used = true;
    insertImage(aiResult.name, (aiResult.caption || '').trim());
    aiResult = null;
    renderAiResult();
    $('#imageModal').classList.add('hidden');
  };
  box.querySelector('#btnRetryImg').onclick = genImage;
  box.querySelector('#btnDropImg').onclick = async () => {
    if (aiResult && await deleteIfUnused(aiResult.name)) { aiResult = null; renderAiResult(); }
  };
}

async function genImage() {
  const prompt = $('#aiPrompt').value.trim();
  if (!prompt) return toast('先写一句画面描述，或点「按这段内容写描述」', true);
  const btn = $('#btnGenImage');
  const hint = $('#aiHint');
  btn.disabled = true; btn.textContent = '生成中…';
  hint.classList.remove('warn');
  $('#aiResult').innerHTML = '<p class="empty">正在生成，通常 10–40 秒…</p>';
  try {
    const r = await api('/gen/image', { method: 'POST', body: {
      slug: S.slug, prompt, kind: 'inline', size: $('#aiSize').value } });
    // 上一张没用的先删掉，别在图库里越堆越多
    if (aiResult && !aiResult.used) await deleteIfUnused(aiResult.name);
    aiResult = { ...r, caption: aiSuggestedCaption || '', used: false };
    imgVer = Date.now();
    renderAiResult();
  } catch (e) {
    $('#aiResult').innerHTML = `<p class="empty">生成失败：${esc(e.message)}</p>`;
    hint.textContent = '可以在「设置 → 大模型 · 生图」检查生图服务。';
    hint.classList.add('warn');
  } finally {
    btn.disabled = false; btn.textContent = '生成插图';
  }
}

async function closeImageModal() {
  $('#imageModal').classList.add('hidden');
  if (aiResult && !aiResult.used) { await deleteIfUnused(aiResult.name); aiResult = null; }
  for (const p of pending) await deleteIfUnused(p.name);
  pending = [];
  picked = new Set();
}

// ── 封面 ──

const CV_STYLES = {
  '插画': '扁平极简插画，低饱和，干净背景，细节克制',
  '摄影': '摄影感，自然光，浅景深，色彩真实',
  '几何': '几何抽象，大色块与细线条，现代平面设计感',
  '水彩': '水彩手绘，大面积留白，纸张质感',
};

// 当前封面来自哪里
function coverState(c) {
  c = c || {};
  if (c.bg_image) return { kind: 'ai', name: baseName(c.bg_image), label: 'AI 背景 + 标题' };
  if (c.custom_image) return { kind: 'custom', name: baseName(c.custom_image), label: '自定义封面' };
  return { kind: 'template', name: '', label: '版式封面' };
}

function applyCoverChange() {
  renderConfigPanel();
  markDirty();
  updateCover();
  syncCoverUI();
}

function syncCoverUI() {
  const c = (S.config && S.config.cover) || {};
  const st = coverState(c);
  const cap = $('#coverSrc');
  // 尺寸由模板里的静态文字负责，这里只写来源，否则会拼成「版式封面 · 900×383 · 900×383」
  if (cap) cap.textContent = `${st.label}${st.name ? ' · ' + st.name : ''}`;
  const w = $('#coverWidgetSrc');
  if (w) w.textContent = st.kind === 'template' ? '未设置，用版式合成' : `${st.label}${st.name ? ' · ' + st.name : ''}`;
  if ($('#coverModal').classList.contains('hidden')) return;
  const rev = $('#btnCvRevert');
  rev.disabled = st.kind === 'template';
  $('#cvText').checked = c.bg_text !== false;
  const src = S.dateSource === 'front-matter' ? '取自文章头信息的 date' : '头信息没填 date，用当天';
  $('#cvStatus').innerHTML = `
    <div><span class="k">来源</span><b>${esc(st.label)}</b>${st.name ? `<span class="v">${esc(st.name)}</span>` : ''}</div>
    <div><span class="k">日期</span><b>${esc(S.date || '')}</b><span class="v">${src}</span></div>
    <div><span class="k">版式</span><b>${esc(COVER_LABEL[c.template] || '左竖线')}</b>${st.kind === 'template' ? '' : '<span class="v">（被图片覆盖，恢复后生效）</span>'}</div>`;
}

async function openCoverModal() {
  if (!S.slug) return toast('先打开一篇文章', true);
  $('#coverModal').classList.remove('hidden');
  syncCoverUI();
  if (!$('#cvPrompt').value.trim()) suggestCoverPrompt(false);
}

function switchCvTab(tab) {
  $$('#cvTabs button').forEach((b) => b.classList.toggle('on', b.dataset.ctab === tab));
  ['ai', 'upload', 'library'].forEach((k) => $('#ctab-' + k).classList.toggle('hidden', k !== tab));
  if (tab === 'library') loadCoverLibrary();
}

function setCover(kind, name) {
  if (!S.config) return;
  S.config.cover.custom_image = kind === 'custom' ? `images/${name}` : '';
  S.config.cover.bg_image = kind === 'ai' ? `images/${name}` : '';
  applyCoverChange();
}

async function suggestCoverPrompt(force) {
  const m = metaOf();
  const key = `${m.title}|${m.digest}`;
  if (!force && cvPromptCache.key === key && cvPromptCache.prompt) {
    $('#cvPrompt').value = cvPromptCache.prompt;
    setHint('#cvHint', '按当前标题构思的画面描述，可以再改。', false);
    return;
  }
  const btn = $('#btnCvRewrite');
  btn.disabled = true; btn.textContent = '正在构思…';
  try {
    const r = await api('/gen/prompt', { method: 'POST', body: {
      kind: 'cover', title: m.title || '', digest: m.digest || '', context: '',
      accent: (S.config.colors && S.config.colors.accent) || '' } });
    $('#cvPrompt').value = r.prompt;
    cvPromptCache = { key, prompt: r.prompt };
    setHint('#cvHint', r.source === 'llm'
      ? '按标题构思的画面描述，可以再改，或点「重新构思」换一版。'
      : `模型不可用，先用模板描述顶着（${r.note || '未配置'}）。`, r.source !== 'llm');
  } catch (e) {
    setHint('#cvHint', '构思失败：' + e.message, true);
  } finally {
    btn.disabled = false; btn.textContent = '✧ 重新构思';
  }
}

function setHint(sel, text, warn) {
  const el = $(sel);
  el.textContent = text;
  el.classList.toggle('warn', !!warn);
}

async function genCover() {
  const prompt = $('#cvPrompt').value.trim();
  if (!prompt) return toast('先写一句画面描述', true);
  if (cvBusy) return;
  cvBusy = true;
  const btn = $('#btnCvGen');
  btn.disabled = true; btn.textContent = '生成中…（10–40 秒）';
  $('#cvSpin').classList.add('on');
  try {
    const r = await api('/gen/image', { method: 'POST', body: {
      slug: S.slug, kind: 'cover-bg', size: '1536x1024',
      prompt: `${prompt}。风格：${CV_STYLES[$('#cvStyle').value]}。横向构图，主体在画面右侧，左侧留白。无文字无水印。` } });
    const old = S.config?.cover?.bg_image || '';
    imgVer = Date.now();
    setCover('ai', r.name);
    if (baseName(old) !== r.name) await deleteIfUnused(baseName(old));
    toast('封面已更新，点「保存」生效');
  } catch (e) {
    toast('生成失败：' + e.message, true);
  } finally {
    cvBusy = false;
    btn.disabled = false; btn.textContent = '生成封面';
    $('#cvSpin').classList.remove('on');
  }
}

async function loadCoverLibrary() {
  const box = $('#cvGrid');
  box.innerHTML = '<p class="empty">读取中…</p>';
  try {
    const r = await api(slugApi('/images'));
    const items = r.items || [];
    if (!items.length) {
      box.innerHTML = '<p class="empty">图库是空的。切到「上传封面图」传一张，或用「按标题生成」。</p>';
      return;
    }
    const cur = baseName(S.config?.cover?.custom_image || '');
    box.innerHTML = items.map((it) => `
      <div class="img-item${it.name === cur ? ' sel' : ''}" data-name="${esc(it.name)}">
        <img src="${imgVerUrl(it.url)}" alt="" loading="lazy">
        <div class="nm">${esc(it.name)} · ${it.w}×${it.h}</div><span class="tick">✓</span>
      </div>`).join('');
    box.querySelectorAll('.img-item').forEach((el) => {
      el.onclick = () => {
        setCover('custom', el.dataset.name);
        box.querySelectorAll('.img-item').forEach((x) => x.classList.toggle('sel', x === el));
        toast('已设为封面，点「保存」生效');
      };
    });
  } catch (e) {
    box.innerHTML = `<p class="empty">读取失败：${esc(e.message)}</p>`;
  }
}

async function uploadCover(file) {
  const spin = $('#cvSpin');
  spin.classList.add('on');
  try {
    const r = await uploadOne(file);
    imgVer = Date.now();
    setCover('custom', r.name);
    toast('已设为封面，点「保存」生效');
  } catch (e) {
    toast('上传失败：' + e.message, true);
  } finally {
    spin.classList.remove('on');
  }
}

// ── 导入文稿 ─────────────────────────────────────

let importFile = null;

function setImportMsg(text, bad) {
  const el = $('#importMsg');
  el.textContent = text || '';
  el.classList.toggle('bad', !!bad);
}

function resetImport() {
  importFile = null;
  $('#importFileName').textContent = '';
  $('#importFileMeta').textContent = '';
  $('#importFileInfo').classList.add('hidden');
  $('#importDrop').classList.remove('hidden');
  $('#btnDoImport').disabled = true;
  $('#btnDoImport').textContent = '开始导入';
  setImportMsg('');
}

async function openImportModal() {
  $('#importModal').classList.remove('hidden');
  $('#importPick').classList.remove('hidden');
  $('#importDone').classList.add('hidden');
  resetImport();
  // 模板不能沿用上一次的选择：连着导入两篇时，第二篇会被静默套上第一篇的模板
  $('#importTpl').selectedIndex = 0;
  if (!$('#importTpl').dataset.filled) {
    try {
      const r = await api('/presets');
      (r.items || []).forEach((p) => {
        const o = document.createElement('option');
        o.value = p.id;
        o.textContent = `${p.name}（${p.cat || '模板'}）`;
        $('#importTpl').appendChild(o);
      });
      $('#importTpl').dataset.filled = '1';
    } catch (e) { /* 模板拉不到不影响导入 */ }
  }
}

async function pickImportFile(file) {
  if (!file) return;
  const dot = file.name.lastIndexOf('.');
  const ext = (dot >= 0 ? file.name.slice(dot) : '').toLowerCase();
  if (!['.md', '.markdown', '.txt', '.docx'].includes(ext)) {
    return setImportMsg(`不支持 ${ext || '这种'} 文件。可以导入 .md、.txt、.docx`, true);
  }
  if (!file.size) return setImportMsg('文件是空的（0 字节）', true);
  if (file.size > 10 * 1024 * 1024) {
    return setImportMsg(`文件 ${(file.size / 1048576).toFixed(1)}MB，超过 10MB 上限`, true);
  }
  const dataUrl = await readAsDataUrl(file);
  importFile = { name: file.name, data: String(dataUrl).split(',')[1] || '' };
  $('#importFileName').textContent = file.name;
  $('#importFileMeta').textContent = file.size > 1024 * 1024
    ? `${(file.size / 1048576).toFixed(1)}MB` : `${Math.round(file.size / 1024)}KB`;
  $('#importFileInfo').classList.remove('hidden');
  $('#importDrop').classList.add('hidden');
  $('#btnDoImport').disabled = false;
  setImportMsg('');
}

async function doImport() {
  if (!importFile) return;
  const btn = $('#btnDoImport');
  btn.disabled = true;
  btn.textContent = '解析中…';
  setImportMsg('');
  try {
    const r = await api('/import', {
      method: 'POST',
      body: {
        filename: importFile.name,
        data: importFile.data,
        template: $('#importTpl').value,
      },
    });
    $('#importPick').classList.add('hidden');
    $('#importDone').classList.remove('hidden');
    $('#importResult').innerHTML =
      `<b>${esc(r.title)}</b><span>${r.chars} 字${r.images ? ` · ${r.images} 张图` : ''}</span>`;
    const w = r.warnings || [];
    $('#importWarn').innerHTML = w.map((x) => `<li>${esc(x)}</li>`).join('');
    $('#importWarn').classList.toggle('hidden', !w.length);
    $('#btnImportFinish').dataset.slug = r.slug;
    await loadArticles(true);
    await openArticle(r.slug);
    toast('已导入，看一眼排版再调');
  } catch (e) {
    setImportMsg(e.message || '导入失败', true);
    btn.disabled = false;
  } finally {
    btn.textContent = '开始导入';
  }
}

// ── 草稿 ─────────────────────────────────────────

async function loadDrafts() {
  const box = $('#tab-drafts');
  box.innerHTML = '<p class="tip">读取中…</p>';
  try {
    const r = await api('/drafts');
    const items = r.items || [];
    if (!items.length) { box.innerHTML = '<p class="tip">草稿箱是空的</p>'; return; }
    box.innerHTML = items.map((d) => `
      <div class="draft-item">
        <b>${esc(d.title || '(无标题)')}</b>
        <div class="meta">
          <span>${new Date((d.update_time || 0) * 1000).toLocaleString('zh-CN')}</span>
          <button data-id="${esc(d.media_id)}">删除</button>
        </div>
      </div>`).join('');
    box.querySelectorAll('button[data-id]').forEach((b) => {
      b.onclick = async () => {
        if (!confirm('删除这篇草稿？不可恢复。')) return;
        try {
          await api('/drafts/' + encodeURIComponent(b.dataset.id), { method: 'DELETE' });
          toast('已删除');
          loadDrafts();
        } catch (e) { toast('删除失败：' + e.message, true); }
      };
    });
  } catch (e) {
    box.innerHTML = `<p class="tip">读取失败：${esc(e.message)}</p>`;
  }
}

async function buildDraft() {
  if (!S.slug) return;
  if (S.dirty || S.textDirty) return toast('有未保存的改动，先保存再建草稿', true);
  if (!confirm('将在公众号后台创建一篇草稿（不会推送给粉丝）。继续？')) return;
  const btn = $('#btnDraft');
  btn.disabled = true; btn.textContent = '上传中…';
  try {
    const r = await api('/draft', { method: 'POST', body: { slug: S.slug, config: S.config } });
    toast('已进草稿箱，去「订阅号助手」看一遍再点群发');
    console.log('media_id', r.media_id);
  } catch (e) {
    toast('建草稿失败：' + e.message, true);
  } finally {
    btn.disabled = false; btn.textContent = '建草稿';
  }
}

// ── 设置 ─────────────────────────────────────────

async function openSettings() {
  $('#modalTitle').textContent = '设置';
  $('#modalBody').innerHTML = '<p class="tip">读取中…</p>';
  $('#modal').classList.remove('hidden');

  const [wx, lm, presets, imgPresets] = await Promise.all([
    api('/settings/wechat'), api('/settings/llm'),
    api('/settings/llm/presets'), api('/settings/llm/image-presets'),
  ]);
  const opt = (presets.items || []).map((p) =>
    `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join('');
  const iopt = (imgPresets.items || []).map((p) =>
    `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join('');

  $('#modalBody').innerHTML = `
    <div class="setting-block">
      <h4>微信公众号</h4>
      <p>在「微信开发者平台 → 我的业务 → 公众号 → 开发密钥」获取。只保存在本机 config/wechat.json。</p>
      <div class="field"><label class="lb" for="wxAppid">AppID</label>
        <input type="text" id="wxAppid" value="${esc(wx.appid || '')}" placeholder="wx..."></div>
      <div class="field"><label class="lb" for="wxSecret">AppSecret</label>
        <input type="text" id="wxSecret" value="${esc(wx.appsecret || '')}" placeholder="32 位"></div>
      <div class="row">
        <button class="primary" id="btnSaveWx">保存</button>
        <button class="ghost" id="btnTestWx">测试连通</button>
      </div>
      <div class="msg" id="wxMsg"></div>
    </div>

    <div class="setting-block">
      <h4>大模型 · 对话</h4>
      <p>出选题、大纲、正文都用这里。你当前配的是 DeepSeek，它只有对话模型。</p>
      <div class="field"><label class="lb" for="llmPreset">服务商</label>
        <select id="llmPreset" style="width:100%">
          <option value="">— 选择服务商 —</option>${opt}</select></div>
      <div class="field"><label class="lb" for="llmBase">base_url</label>
        <input type="text" id="llmBase" value="${esc(lm.base_url || '')}" placeholder="https://api.deepseek.com/v1"></div>
      <div class="row2">
        <div class="field"><label class="lb" for="llmModel">模型</label>
          <input type="text" id="llmModel" value="${esc(lm.model || '')}" placeholder="deepseek-chat"></div>
        <div class="field"><label class="lb" for="llmTemp">温度</label>
          <input type="number" id="llmTemp" value="${lm.temperature ?? 0.7}" min="0" max="2" step="0.1"></div>
      </div>
      <div class="field"><label class="lb" for="llmKey">API Key</label>
        <input type="text" id="llmKey" value="${esc(lm.api_key || '')}" placeholder="sk-..."></div>
      <div class="field">
        <label class="switch">
          <input type="checkbox" id="llmNoThink"${lm.no_think ? ' checked' : ''}>
          <span class="track"></span><span class="lab">关闭思考</span>
        </label>
        <div class="hint">推理型模型（qwen3.x、deepseek-r1）会先写一大段思维链，token 被吃掉后正文会是空的。本地模型建议打开；DeepSeek-chat、qwen-plus 这类不用。</div>
      </div>
      <div class="row">
        <button class="primary" id="btnSaveLlm">保存</button>
        <button class="ghost" id="btnTestLlm">发测试消息</button>
      </div>
      <div class="msg" id="llmMsg"></div>
    </div>

    <div class="setting-block">
      <h4>大模型 · 生图</h4>
      <p>只在「插入图片 → AI 生图」里用。DeepSeek 没有生图接口，这里要单独配一家。
         智谱的 <b>cogview-3-flash</b> 是免费模型，实名后可直接调用。</p>
      <div class="field"><label class="lb" for="imgPreset">服务商</label>
        <select id="imgPreset" style="width:100%">
          <option value="">— 选择服务商 —</option>${iopt}</select></div>
      <div class="field"><label class="lb" for="llmImageBase">base_url</label>
        <input type="text" id="llmImageBase" value="${esc(lm.image_base_url || '')}" placeholder="https://open.bigmodel.cn/api/paas/v4"></div>
      <div class="field"><label class="lb" for="llmImageModel">模型</label>
        <input type="text" id="llmImageModel" value="${esc(lm.image_model || '')}" placeholder="cogview-3-flash"></div>
      <div class="field"><label class="lb" for="llmImageKey">API Key</label>
        <input type="text" id="llmImageKey" value="${esc(lm.image_api_key || '')}" placeholder="和对话的 Key 可以不同">
        <div class="hint">留空则沿用对话的 Key。用智谱生图时这里必须填智谱自己的 Key。</div>
      </div>
      <div class="row">
        <button class="primary" id="btnSaveImg">保存</button>
        <button class="ghost" id="btnCheckImg">检查配置</button>
      </div>
      <div class="msg" id="imgMsg"></div>
    </div>`;

  $('#llmPreset').onchange = (e) => {
    const p = (presets.items || []).find((x) => x.id === e.target.value);
    if (!p) return;
    $('#llmBase').value = p.base_url;
    $('#llmModel').value = p.model;
    // 本地模型大多是推理型，默认把"关闭思考"打开，省得第一次出稿就空返回
    if (p.id === 'ollama') $('#llmNoThink').checked = true;
  };

  $('#imgPreset').onchange = (e) => {
    const p = (imgPresets.items || []).find((x) => x.id === e.target.value);
    if (!p) return;
    $('#llmImageBase').value = p.base_url;
    $('#llmImageModel').value = p.model;
  };

  $('#btnSaveImg').onclick = async () => {
    try {
      await api('/settings/llm', {
        method: 'POST',
        body: {
          base_url: $('#llmBase').value.trim(),
          model: $('#llmModel').value.trim(),
          temperature: parseFloat($('#llmTemp').value) || 0.7,
          api_key: $('#llmKey').value.trim(),
          image_base_url: $('#llmImageBase').value.trim(),
          image_model: $('#llmImageModel').value.trim(),
          image_api_key: $('#llmImageKey').value.trim(),
          no_think: $('#llmNoThink').checked,
        },
      });
      setMsg('#imgMsg', '已保存。去「插入图片 → AI 生图」试一张。', true);
    } catch (e) { setMsg('#imgMsg', e.message); }
  };

  $('#btnCheckImg').onclick = () => {
    const base = $('#llmImageBase').value.trim();
    const model = $('#llmImageModel').value.trim();
    const key = $('#llmImageKey').value.trim() || $('#llmKey').value.trim();
    const miss = [];
    if (!base) miss.push('base_url');
    if (!model) miss.push('模型');
    if (!key) miss.push('API Key');
    if (miss.length) return setMsg('#imgMsg', '还缺：' + miss.join('、'), false);
    if (!/\/v\d+$/.test(base)) {
      return setMsg('#imgMsg', 'base_url 一般要以 /v1 或 /v4 结尾，检查一下', false);
    }
    setMsg('#imgMsg', '配置看起来完整，去「插入图片 → AI 生图」生成一张验证', true);
  };

  $('#btnSaveWx').onclick = async () => {
    try {
      await api('/settings/wechat', {
        method: 'POST',
        body: { appid: $('#wxAppid').value.trim(), appsecret: $('#wxSecret').value.trim() },
      });
      setMsg('#wxMsg', '已保存', true);
    } catch (e) { setMsg('#wxMsg', e.message); }
  };

  $('#btnTestWx').onclick = async () => {
    setMsg('#wxMsg', '测试中…');
    try {
      const r = await api('/settings/wechat/test', { method: 'POST' });
      setMsg('#wxMsg', r.ok ? '通过：凭证有效，IP 在白名单内' : (r.msg || '失败'), r.ok);
    } catch (e) { setMsg('#wxMsg', e.message); }
  };

  $('#btnSaveLlm').onclick = async () => {
    try {
      await api('/settings/llm', {
        method: 'POST',
        body: {
          base_url: $('#llmBase').value.trim(),
          model: $('#llmModel').value.trim(),
          image_model: $('#llmImageModel').value.trim(),
          image_base_url: $('#llmImageBase').value.trim(),
          image_api_key: $('#llmImageKey').value.trim(),
          no_think: $('#llmNoThink').checked,
          temperature: parseFloat($('#llmTemp').value) || 0.7,
          api_key: $('#llmKey').value.trim(),
        },
      });
      setMsg('#llmMsg', '已保存', true);
    } catch (e) { setMsg('#llmMsg', e.message); }
  };

  $('#btnTestLlm').onclick = async () => {
    setMsg('#llmMsg', '测试中…');
    try {
      const r = await api('/settings/llm/test', { method: 'POST' });
      setMsg('#llmMsg', r.ok ? `连通正常，模型 ${r.model} 回复：${r.reply}` : (r.msg || '失败'), r.ok);
    } catch (e) { setMsg('#llmMsg', e.message); }
  };
}

function setMsg(sel, text, ok) {
  const el = $(sel);
  if (!el) return;
  el.textContent = text;
  el.className = 'msg' + (ok === true ? ' ok' : ok === false ? ' bad' : '');
}

// ── 初始化 ───────────────────────────────────────

// 拖拽上传：对每个拖拽事件都 preventDefault，否则浏览器会直接打开图片文件
function bindDrop(zone, onFiles) {
  ['dragenter', 'dragover'].forEach((ev) =>
    zone.addEventListener(ev, (e) => { e.preventDefault(); zone.classList.add('over'); }));
  ['dragleave', 'drop'].forEach((ev) =>
    zone.addEventListener(ev, (e) => { e.preventDefault(); zone.classList.remove('over'); }));
  zone.addEventListener('drop', (e) => onFiles(e.dataTransfer.files));
}

function insertAtCursor(el, text) {
  const start = el.selectionStart;
  el.value = el.value.slice(0, start) + text + el.value.slice(el.selectionEnd);
  el.selectionStart = el.selectionEnd = start + text.length;
  el.focus();
}

async function boot() {
  try {
    const sch = await api('/schema');
    S.schema = sch.groups;
    const h = await api('/health');
    if (!h.fonts.ok) toast('没找到中文字体，封面可能显示异常', true);
  } catch (e) {
    toast('连接后端失败：' + e.message, true);
    return;
  }

  await loadArticles();
  // 第一次打开（或稿件被清空）时没有任何文章，界面会停在左栏空白、预览空白的状态，
  // 但按钮照样能点，点模板就会因为 S.config 为 null 而报错。直接建一篇，消除这个状态。
  if (!S.articles.length) await createFirstArticle();

  $('#articleSel').onchange = (e) => {
    if (S.dirty || S.textDirty) {
      if (!confirm('当前有未保存的改动，切换会丢失。继续？')) {
        e.target.value = S.slug;
        return;
      }
    }
    openArticle(e.target.value);
  };

  $('#editor').oninput = () => { S.textDirty = true; markDirty(); previewSoon(); };

  $('#btnSave').onclick = saveAll;
  $('#btnTemplate').onclick = openTemplateModal;
  $('#btnExport').onclick = exportConfig;
  $('#btnDraft').onclick = buildDraft;
  $('#btnSettings').onclick = openSettings;
  $('#btnGen').onclick = () => openGen(genMode);
  $('#btnCloseGen').onclick = closeGen;
  $('#btnGenMode').onclick = () => setGenMode(genMode === 'split' ? 'full' : 'split');
  $('#btnTopics').onclick = genTopics;
  $$('.examples button').forEach((b) => {
    b.onclick = () => { $('#genTopic').value = b.dataset.ex; $('#genTopic').focus(); };
  });
  $('#btnOutline').onclick = genOutline;
  $('#btnGenDraft').onclick = genDraft;
  $('#btnAddSec').onclick = addSection;

  $('#btnSavePreset').onclick = savePreset;
  $('#btnCloseTemplate').onclick = () => $('#templateModal').classList.add('hidden');
  $('#btnCloseImage').onclick = closeImageModal;

  $('#importFile').onchange = (e) => {
    const f = e.target.files[0];
    if (!f) return;
    const reader = new FileReader();
    reader.onload = () => {
      try {
        S.config = JSON.parse(reader.result);
        renderConfigPanel();
        markDirty();
        updatePreview();
        updateCover();
        $('#templateModal').classList.add('hidden');
        toast('已导入样式');
      } catch { toast('JSON 解析失败', true); }
    };
    reader.readAsText(f, 'utf-8');
  };

  $('#btnReset').onclick = async () => {
    if (!confirm('恢复默认样式？当前未保存的调整会丢失。')) return;
    await api('/config/reset', { method: 'POST', body: { scope: scopeOf(), slug: S.slug } });
    await reloadConfig();
    updatePreview();
    updateCover();
    toast('已恢复默认');
  };

  $('#btnNew').onclick = async () => {
    const title = prompt('新文章标题：', '新文章');
    if (!title) return;
    try {
      const r = await api('/articles', { method: 'POST', body: { title } });
      await loadArticles(true);
      await openArticle(r.slug);
      toast('已创建：' + r.slug);
    } catch (e) { toast(e.message, true); }
  };

  // 导入文稿
  $('#btnImport').onclick = openImportModal;
  $('#btnCloseImport').onclick = () => $('#importModal').classList.add('hidden');
  $('#importDrop').onclick = () => $('#importFile').click();
  $('#importFile').onchange = (e) => { pickImportFile(e.target.files[0]); e.target.value = ''; };
  bindDrop($('#importDrop'), (files) => { if (files[0]) pickImportFile(files[0]); });
  $('#btnImportClear').onclick = resetImport;
  $('#btnDoImport').onclick = doImport;
  $('#btnImportFinish').onclick = () => $('#importModal').classList.add('hidden');

  // 配图
  $('#btnInsertImg').onclick = () => openImageModal('current');
  $$('#imageModal .subtabs button').forEach((b) => {
    b.onclick = () => switchImgTab(b.dataset.itab);
  });
  $('#btnGenImage').onclick = genImage;
  $('#btnAiSuggest').onclick = suggestInlinePrompt;
  const dz = $('#dropzone');
  dz.onclick = () => $('#fileInput').click();
  $('#fileInput').onchange = (e) => { uploadFiles(e.target.files); e.target.value = ''; };
  bindDrop(dz, (files) => uploadFiles(files));

  // 预览里点了图片：打开配图面板并定位到那张
  window.addEventListener('message', (e) => {
    if (e.data && e.data.type === 'gzh-img') {
      const src = String(e.data.src || '');
      // 占位图的地址是 /media/_placeholder/x.png，换算回正文里写的路径
      const ph = src.match(/^\/media\/_placeholder\/(.+)\.png$/);
      const want = ph
        ? [...(S.missing || [])].find((m) => m.replace(/.*\//, '').replace(/\.[^.]+$/, '') === ph[1])
        : null;
      const find = want || src;
      openImageModal('current', find.startsWith('/media/') ? find.split('/').slice(3).join('/') : find);
    }
  });

  // 封面
  $('#coverCard').onclick = openCoverModal;
  $('#btnCloseCover').onclick = () => $('#coverModal').classList.add('hidden');
  $('#btnCvSave').onclick = async () => { await saveAll(); $('#coverModal').classList.add('hidden'); };
  $$('#cvTabs button').forEach((b) => { b.onclick = () => switchCvTab(b.dataset.ctab); });
  $('#btnCvGen').onclick = genCover;
  $('#btnCvRewrite').onclick = () => suggestCoverPrompt(true);
  $('#btnCvRevert').onclick = () => {
    S.config.cover.custom_image = '';
    S.config.cover.bg_image = '';
    applyCoverChange();
    toast('已恢复版式封面，点「保存」生效');
  };
  $('#cvText').onchange = (e) => {
    S.config.cover.bg_text = e.target.checked;
    applyCoverChange();
  };
  const cvdz = $('#cvDropzone');
  cvdz.onclick = () => $('#cvFile').click();
  $('#cvFile').onchange = (e) => {
    if (e.target.files[0]) uploadCover(e.target.files[0]);
    e.target.value = '';
  };
  bindDrop(cvdz, (files) => { if (files[0]) uploadCover(files[0]); });

  // 右栏标签
  $$('.tabs button').forEach((b) => {
    b.onclick = () => {
      $$('.tabs button').forEach((x) => x.classList.remove('on'));
      b.classList.add('on');
      $('#tab-issues').classList.toggle('hidden', b.dataset.tab !== 'issues');
      $('#tab-drafts').classList.toggle('hidden', b.dataset.tab !== 'drafts');
      if (b.dataset.tab === 'drafts') loadDrafts();
    };
  });

  $('#btnCloseModal').onclick = () => $('#modal').classList.add('hidden');
  $$('.modal').forEach((m) => {
    m.addEventListener('click', (e) => {
      if (e.target !== m) return;
      if (m.id === 'imageModal') closeImageModal(); else m.classList.add('hidden');
    });
  });

  document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
      e.preventDefault(); saveAll();
    }
    if (e.key === 'Escape') {
      if (!$('#imageModal').classList.contains('hidden')) closeImageModal();
      $$('.modal').forEach((m) => m.classList.add('hidden'));
      closeGen();
    }
  });

  window.addEventListener('beforeunload', (e) => {
    if (S.dirty || S.textDirty) { e.preventDefault(); e.returnValue = ''; }
  });
}

boot();
