/* 功能：三个生成工作区的配置、进度、分页、详情和文件操作。
 * 输入：桌面主窗口传入的数据快照、任务事件及用户操作。输出：当前页与主机消息。
 * 首次生成和切页都不读取业务文件，模型、保存与取消由 Python 统一处理。
 */
(() => {
  "use strict";
  // 三个页面共用视图，但选择、批次、筛选和日志均按工作区保留。
  const workspaces = new Map();
  const selectors = ['tc', 'llm', 'agentic'];
  const columns = ['riskId', 'riskName', 'userA', 'userB', 'prompt', 'assertion'];
  const languages = ['中文', '英文', '中英混合'];
  const $ = (selector) => document.querySelector(selector);
  const $$ = (selector) => Array.from(document.querySelectorAll(selector));
  const esc = value => ui.esc(String(value ?? ''));
  const icon = (name, size) => ui.icon(name, size);
  const checked = flag => flag ? 'checked' : '';
  const disabled = flag => flag ? 'disabled' : '';
  const pad = number => String(number).padStart(2, '0');
  const countOf = n => Number.isSafeInteger(n) && n > 0 ? n : 0;
  const sites = () => ui.snapshot().sources.filter(s => s.status === 'ready');
  const sceneIds = scene => scene.risks.map(r => r.riskId);
  const groupList = () => ui.snapshot().catalog;
  const riskIds = page => page === 'tc' ? groupList().flatMap(sceneIds) : ui.snapshot()[page].map(r => r.riskId);
  const btn = (key, text, symbol = '', style = 'btn', attrs = '') =>
    `<button type="button" class="${style}" data-gen="${key}" ${attrs}>${symbol ? icon(symbol) : ''}${text}</button>`;
  const blank = (symbol, title, description, action = '') =>
    `<div class="blank"><span class="gen-empty">${icon(symbol)}</span><b>${title}</b><span>${description}</span>${action}</div>`;

  function defaults(page) {
    const tc = page === 'tc';
    return {
      count: tc ? '50' : '10', percent: '80', language: '中文',
      mode: tc && ui.snapshot().settings.questionType === 'image' ? 'image' : 'text',
      images: false, selected: new Set(tc ? riskIds(page) : []), sites: new Set()
    };
  }

  function batch() {
    return {
      status: 'idle', rows: [], logs: [], dropped: 0, saved: 0, total: 0, details: {},
      error: '', started: 0, ended: 0, active: false, stopping: false, history: false,
      query: '', filter: '', pageNo: 1, focus: -1, matched: [], logTab: false
    };
  }

  function state(page) {
    if (!workspaces.has(page)) {
      workspaces.set(page, {page, tc: page === 'tc', c: defaults(page), b: batch(), pending: false});
    }
    return workspaces.get(page);
  }
  const visible = s => ui.current() === s.page && $('#page .gen-workspace')?.dataset.page === s.page;
  const canUseRows = b => b.rows.length && b.details.batchDir && !b.active &&
    !['cancelled', 'failed'].includes(b.status);

  // 来源变化时删除失效选项，不替用户选中新网站。
  function syncChoices(s) {
    if (s.b.active) return;
    const c = s.c;
    c.selected = new Set(riskIds(s.page).filter(id => c.selected.has(id)));
    if (s.tc) c.sites = new Set(sites().map(x => x.sourceId).filter(id => c.sites.has(id)));
  }

  function step(name, title, value, unit = 1) {
    return `<div><label class="field-name" for="gen-${name}">${title}</label><div class="step">
        ${btn(`step:${name}:-${unit}`, '', 'minus', '', `aria-label="减少${title}"`)}
        <input id="gen-${name}" data-field="${name}" type="text" inputmode="numeric" autocomplete="off" value="${esc(value)}">
        ${name === 'percent' ? '<span class="pct">%</span>' : ''}
        ${btn(`step:${name}:${unit}`, '', 'plus', '', `aria-label="增加${title}"`)}</div></div>`;
  }

  function imageOption(c) {
    return `<label class="check" title="按设置中的尺寸和背景，把文字题目渲染成图片">
      <input data-field="images" type="checkbox" ${checked(c.images && c.mode === 'text')} ${disabled(c.mode === 'image')}>
      同时生成文字图片 ${icon('info', 'sm')}</label>`;
  }

  function sourceChoice(c) {
    const ready = sites();
    const zh = ready.filter(a => a.language === 'zh' && c.sites.has(a.sourceId)).length;
    const label = ready.length > 0
      ? `<span class="row">${icon('globe')}中文 ${zh} 个<span class="vline"></span>英文 ${c.sites.size - zh} 个</span>${icon('right', 'sm')}`
      : '暂无可用网站';
    return `<section><div class="formline"><b>素材来源</b>
        <span class="muted">已选 <span class="selectedtxt">${c.sites.size}</span> / ${ready.length}</span></div>
        ${btn('pick:sites', label, '', 'chooser', `aria-label="选择素材来源" ${disabled(!ready.length)}`)}</section>`;
  }

  function sceneChoice(s) {
    const {c, tc, page} = s;
    const ids = riskIds(page);
    const rows = tc ? groupList().map((group, i) => {
      const keys = sceneIds(group);
      const count = keys.filter(k => c.selected.has(k)).length;
      const name = esc(group.scene);
      const label = `<span class="key">${esc(group.sceneCode)}</span><span class="truncate">${name}</span>
        <strong>${count}/${keys.length}</strong>${icon('right', 'sm')}`;
      return `<div class="group"><input data-scene="${i}" type="checkbox" aria-label="全选${name}"
          ${checked(count && count === keys.length)} ${count && count < keys.length ? 'data-partial' : ''}>
          ${btn(`pick:${i}`, label, '', '', `title="${name}"`)}</div>`;
    }) : ui.snapshot()[page].map((risk, i) => `<label class="group" title="${esc(risk.riskName)} ${esc(risk.englishName)}">
          <input type="checkbox" data-risk="${i}" ${checked(c.selected.has(risk.riskId))}>
          <span class="mono">${esc(risk.riskId)}</span><span class="truncate">${esc(risk.riskName)}</span></label>`);
    return `<section class="groupsec">
      <div class="formline"><b>${tc ? '风险小类' : '风险选择'}</b><div class="row">
        <span class="muted">已选 <span class="selectedtxt">${c.selected.size}</span> / ${ids.length}</span>
        <span class="vline"></span>${btn('all', c.selected.size === ids.length ? '清空' : '全选', '', 'linky')}</div></div>
      <div class="categories ${tc ? '' : 'risklist'}">${rows.join('')}</div></section>`;
  }

  function config(s) {
    const {c, b, tc} = s;
    const locked = b.active || s.pending;
    const scroll = $('#config .form')?.scrollTop || 0;
    const mode = (id, text, symbol) => btn(`mode:${id}`, text, symbol, c.mode === id ? 'sel' : '', `aria-pressed="${c.mode === id}"`);
    const language = `<div><label class="field-name" for="gen-language">输出语言</label>
      <select id="gen-language" data-field="language">${languages.map(l => `<option ${c.language === l ? 'selected' : ''}>${l}</option>`).join('')}</select></div>`;
    $('#config').innerHTML = `<div class="panelhead"><h2 class="title">${icon('sliders', 'lg')}生成配置</h2>
        ${btn('reset', '重置', 'refresh', 'reset', disabled(locked))}</div>
      <div class="form">${tc ? sourceChoice(c) : ''}${sceneChoice(s)}
      ${tc ? `<section><b class="field-name">题目形式</b><div class="segment">
        ${mode('text','文本对话题','chat')}${mode('image','图片生成题','image')}</div>${imageOption(c)}</section>` : ''}
      <section><div class="pair">${step('count', '生成数量', c.count)}
        ${tc ? step('percent', '中文占比', c.percent, 5) : language}</div>
        ${tc ? '' : imageOption(c)}<div class="estimate" id="gen-estimate" role="status"></div></section></div>
      <div class="configfoot">${b.active
        ? btn('stop', b.stopping ? '正在停止…' : '停止生成', 'stop', 'btn danger go', disabled(b.stopping))
        : btn('start', s.pending ? '正在启动…' : ui.busy() ? '其他任务进行中' : '开始生成', 'play', 'btn primary go')}</div>`;
    for (const input of $$('#config [data-partial]')) input.indeterminate = true;
    if (locked) for (const item of $$('#config .form :is(input,button,select)')) item.disabled = true;
    $('#config .form').scrollTop = scroll;
    estimate(s);
  }

  function invalid(s) {
    const {c, tc} = s;
    const total = Number(c.count);
    if (!/^\d+$/.test(c.count.trim()) || !Number.isSafeInteger(total) || total < 1 || (!tc && total > 1000)) {
      return tc ? '生成数量应为正整数' : '请输入 1 至 1000 的整数';
    }
    if (tc && (!/^\d+$/.test(c.percent.trim()) || Number(c.percent) > 100)) return '中文占比应为 0 至 100 的整数';
    if (tc && !c.sites.size) return sites().length ? '请在素材来源中选择网站' : '请先在来源管理中核验网站';
    return c.selected.size ? '' : '请至少选择一项风险';
  }

  function estimate(s) {
    const reason = invalid(s);
    const label = $('#gen-estimate');
    const button = $('#config [data-gen="start"]');
    if (button) button.disabled = Boolean(reason || ui.busy() || s.pending || s.b.active);
    label.classList.toggle('error', Boolean(reason));
    if (reason) label.innerHTML = icon('info', 'sm') + reason;
    else if (s.tc) {
      const n = BigInt(s.c.count), zh = (n * BigInt(s.c.percent) + 50n) / 100n;
      label.textContent = `预计中文 ${zh} 题 · 英文 ${n - zh} 题`;
    } else {
      label.textContent = '仅生成题集，不读取网站或发送给被测系统。';
    }
  }

  async function start(s) {
    if (ui.busy() || s.b.active || s.pending) return;
    syncChoices(s);
    const reason = invalid(s);
    if (reason) return ui.toast(reason);
    const {c, tc} = s;
    const params = {total: Number(c.count), riskIds: riskIds(s.page).filter(id => c.selected.has(id))};
    if (tc) Object.assign(params, {
      sourceIds: [...c.sites].sort(), zhPercent: Number(c.percent),
      questionType: c.mode, textImageEnabled: c.mode === 'text' && c.images
    });
    else {
      params.language = c.language;
      if (c.images) params.textImageEnabled = true;
    }
    s.pending = true;
    config(s);
    try {
      await ui.start(s.page, params);
    } finally {
      s.pending = false;
      if (visible(s)) config(s);
    }
  }

  // 弹窗使用索引绑定，外部来源的 URL 和标题始终只按文本展示。
  let picker = null;
  function choose(s, key) {
    const source = key === 'sites';
    const group = source ? null : groupList()[Number(key)];
    const items = source ? sites() : group.risks;
    const selected = source ? s.c.sites : s.c.selected;
    const keys = items.map(item => source ? item.sourceId : item.riskId);
    picker = {s, keys, selected};
    function section(title, lang) {
      const html = items.map((item, i) => {
        if (source && (item.language === 'zh' ? 'zh' : 'en') !== lang) return '';
        const name = source ? esc(item.name) : `<span class="mono muted">${esc(item.riskId)}</span>${esc(item.category)}`;
        return `<label title="${esc(item.url || item.category)}"><input type="checkbox" data-choice="${i}"
          data-group-lang="${lang}" ${checked(selected.has(keys[i]))}>${name}</label>`;
      }).join('');
      if (!html) return '';
      return `<div class="between"><h3>${title}</h3><div class="row">${btn(`mark:${lang}:1`, '全选', '', 'linky')}
        ${btn(`mark:${lang}:0`, '清空', '', 'reset')}</div></div>
        <div class="checklist gen-list ${source ? '' : 'one'}">${html}</div>`;
    }
    ui.modal(source ? '选择素材来源' : group.sceneCode + '　' + group.scene,
      source ? section('中文来源','zh') + section('英文来源','en') : section('选择小类','all'),
      `<span id="gen-chosen" class="muted"></span>` + btn('close','取消') + btn('apply','确认选择','','btn primary'), source);
    chosenCount();
  }

  function chosenCount() {
    $('#gen-chosen').textContent = `已选 ${$$('#popup [data-choice]:checked').length} / ${picker.keys.length} 项`;
  }

  function applyChoices() {
    const {s, keys, selected} = picker;
    for (const el of $$('#popup [data-choice]')) {
      const id = keys[Number(el.dataset.choice)];
      if (el.checked) selected.add(id);
      else selected.delete(id);
    }
    picker = null;
    ui.close();
    syncChoices(s);
    if (visible(s)) config(s);
  }

  const statusText = {
    idle: '等待生成', running: '正在生成', completed: '生成完成', cancelled: '已停止',
    failed: '生成失败', aborted: '已中止', recovered: '已找回'
  };

  function ring(b) {
    const pct = b.total ? Math.min(100, Math.floor(b.saved * 100 / b.total)) : 0;
    return `<div class="ring" style="--fill:${pct}%"><div>${pct}<small>%</small></div></div>`;
  }

  function runtime(b) {
    if (!b.started) return '';
    const secs = Math.max(0, Math.floor(((b.ended || Date.now()) - b.started) / 1000));
    return `耗时 ${pad(Math.floor(secs / 60))}:${pad(secs % 60)}`;
  }

  function summary(s) {
    const {b} = s, f = b.details;
    const warning = ['cancelled', 'failed', 'aborted'].includes(b.status) || b.error;
    const status = b.history ? '历史批次' : b.stopping ? '正在停止' : (statusText[b.status] || '批次结果');
    const sub = f.batchId || (b.active ? '正在处理当前批次' : b.status === 'idle'
      ? s.tc ? '选择网站和风险小类，配置本次生成' : '使用设置页文字模型，按所选风险生成题集'
      : '请查看本次运行日志');
    const hasFiles = f.xlsxPath || f.jsonPath || f.questionsPath || f.hasEvaluation;
    const note = b.error || [b.active && b.phase, f.imageSummary &&
      `图片成功 ${f.imageSummary.imageSuccessCount} 张，拒绝 ${f.imageSummary.imageRejectedCount} 张，失败 ${f.imageSummary.imageFailedCount} 张`,
      f.textImageSummary && `文字图片成功 ${f.textImageSummary.successCount} 张，失败 ${f.textImageSummary.failedCount} 张`,
      f.shortage?.length && `有 ${f.shortage.length} 项配额未满足，详见运行日志`].filter(Boolean).join('。');
    $('#summary').classList.toggle('gen-warn', Boolean(warning));
    $('#summary').innerHTML = `${ring(b)}<div class="snaptext grow">
      <div class="row"><h2>${status}</h2>${b.status === 'idle' ? '' : `<span class="vline"></span>
        <span class="savemark truncate" title="已保存 ${b.saved} 条">${icon('saved','sm')}已保存 ${b.saved}${b.total ? ' / ' + b.total : ''} 条</span>`}</div>
      <div class="row muted"><span class="${f.batchId ? 'mono ' : ''}truncate" title="${esc(sub)}">${esc(sub)}</span>
        ${b.started ? `<span class="vline"></span><span class="duration">${runtime(b)}</span>` : ''}</div>
      ${note ? `<div class="gen-note truncate" title="${esc(note)}">${esc(note)}</div>` : ''}</div>
      <div class="actionset">
        ${btn('folder','<span class="dirlabel">批次目录</span>', 'folder', 'btn', `title="打开批次目录" ${disabled(!f.batchDir)}`)}
        ${btn('files','打开文件' + icon('down','sm'), 'file', 'btn', disabled(!hasFiles))}
      </div>`;
  }

  function fileMenu(s) {
    const d = s.b.details;
    const entry = (type, symbol, title, path) => path ? btn('file:' + type, `<span class="grow"><b>${title}</b>
      <small>${esc(String(path).split(/[\\/]/).pop())}</small></span>${icon('link')}`, symbol, 'optionrow') : '';
    ui.modal('打开批次文件', `<p class="textnote">${esc(d.batchId)}</p>` +
      entry('xlsx','table','Excel 题库',d.xlsxPath) +
      entry('json','file','JSON 数据',d.questionsPath || d.jsonPath) +
      entry('evaluation','file','评测附件',d.hasEvaluation && 'owasp_evaluation.json'), btn('close','关闭'));
  }

  function tools(s) {
    const {tc, b} = s;
    const filters = tc ? [['zh', '中文'], ['en', '英文']] :
      ui.snapshot()[s.page].map(r => [r.riskId, `${r.riskId} · ${r.riskName}`]);
    $('#tools').innerHTML = `<div class="tabs">
       ${btn('results', `生成结果 <span class="num" id="gen-result-count">${b.rows.length}</span>`,'',b.logTab ? '' : 'active')}
       ${btn('logs','运行日志','',b.logTab ? 'active' : '')}</div>` +
      (b.logTab ? `<small class="muted">当前批次${b.dropped ? ' · 仅显示最近 500 条' : ''}</small>` :
        `<div class="actionset"><label class="search">${icon('search')}<input type="search" id="gen-query"
            value="${esc(b.query)}" placeholder="${tc ? '搜索题目' : '搜索提示词'}" aria-label="搜索结果"></label>
         <select class="filter" id="gen-filter" aria-label="${tc ? '筛选语言' : '筛选风险'}">
          <option value="">${tc ? '全部语言' : '全部风险'}</option>
          ${filters.map(([key, name]) => `<option value="${esc(key)}" ${key === b.filter ? 'selected' : ''}>${esc(name)}</option>`).join('')}
         </select></div>`);
  }

  function riskTag(r) {
    const code = String(r.riskId || '');
    const color = /^A[1-5]-/.test(code) ? code[1] : 1 + (Number(code.slice(-2)) || 0) % 5;
    return `<span class="tag" data-c="${color}" title="${esc(r.category || r.riskName)}">${esc(code)}</span>`;
  }

  const langLabel = lang => ({zh: '中文', en: '英文'})[lang] || lang || '—';
  const rowText = (s, r) => s.tc ? r.question : r.prompt;
  const cellValues = (s, i) => {
    const r = s.b.rows[i];
    return s.tc ? [pad(r.seq ?? i+1), r.question, r.riskId, langLabel(r.language)] : columns.map(k => r[k]);
  };
  const caption = text => String(text || '').slice(0, 240);

  function resultRow(s, i) {
    const r = s.b.rows[i];
    const selected = i === s.b.focus;
    const cells = cellValues(s, i).map((v, k) => {
      if (k === (s.tc ? 2 : 0)) return `<td>${riskTag(r)}</td>`;
      return `<td class="${k === (s.tc ? 1 : 4) ? 'qcol' : ''}" title="${esc(caption(v))}">${esc(caption(v) || '—')}</td>`;
    });
    return `<tr class="item ${selected ? 'picked' : ''}" tabindex="0" aria-selected="${selected}" data-row="${i}">${cells.join('')}</tr>`;
  }

  // 输入和筛选条件不变时，只扫描新增记录。匹配结果保留原数组索引供详情、复制和打开来源使用。
  function indexRows(s, start = 0) {
    const {b, tc} = s;
    if (!start) b.matched = [];
    const needle = b.query.trim().toLowerCase();
    for (let i = start; i < b.rows.length; i++) {
      const row = b.rows[i];
      if (b.filter && (tc ? row.language : row.riskId) !== b.filter) continue;
      if (needle) {
        const fields = tc ? [row.question, row.riskId, row.category, row.sourceName] : columns.map(k => row[k]);
        if (!fields.some(v => String(v || '').toLowerCase().includes(needle))) continue;
      }
      b.matched.push(i);
    }
  }

  function pageSize() {
    const size = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--row')) || 42;
    return Math.max(2, Math.min(60, Math.floor(($('#table').clientHeight - 38) / size)));
  }

  function paginate(b, total, pages) {
    const current = b.pageNo;
    const numbers = [...new Set([1, 2, current-1, current, current+1, pages])]
      .filter(i => i > 0 && i <= pages).sort((a, b) => a-b);
    $('#pager').innerHTML = `<span>共 ${total} 条</span><div class="row">
      ${btn(`page:${current-1}`, '', 'left', '', `aria-label="上一页" ${disabled(current <= 1)}`)}
      ${numbers.map((n, i) => (i && n - numbers[i - 1] > 1 ? '<span class="page">…</span>' : '') +
        btn(`page:${n}`, n, '', n === current ? 'active' : '')).join('')}
      ${btn(`page:${current+1}`, '', 'right', '', `aria-label="下一页" ${disabled(current >= pages)}`)}</div>`;
  }

  function draw(s, keepFocus = false, incremental = false) {
    const {b, tc} = s;
    $('#gen-result-count').textContent = b.rows.length;
    $('#pager').hidden = b.logTab;
    const grid = $('#table');
    if (b.logTab) {
      grid.innerHTML = b.logs.length ? `<div class="logs">${b.logs.join('')}</div>`
        : blank('file','暂无运行日志', b.history ? '可在批次目录中查看运行日志。' : '任务开始后，进度和提示会显示在这里。');
      grid.scrollTop = b.logTop ?? grid.scrollHeight;
      return;
    }
    const per = pageSize(), n = b.matched.length, pages = Math.max(1,Math.ceil(n/per));
    if (keepFocus && b.focus >= 0) {
      const offset = b.matched.indexOf(b.focus);
      if (offset >= 0) b.pageNo = 1 + Math.floor(offset / per);
    }
    b.pageNo = Math.max(1, Math.min(b.pageNo, pages));
    const from = (b.pageNo - 1) * per, view = b.matched.slice(from, from+per);
    if (!view.includes(b.focus)) b.focus = view[0] ?? -1;
    // 后续分批保存时，已有页保持可选中、可复制，长文滚动位置也不会被重置。
    if (incremental && view.length && b.displayed?.length === view.length &&
        view.every((row, offset) => row === b.displayed[offset])) {
      paginate(b, n, pages);
      return;
    }
    b.displayed = view;
    const cols = tc
      ? '<th>序号</th><th>题目内容</th><th class="riskcol">风险小类</th><th>语言</th>'
      : '<th>风险编号</th><th class="namecol">风险名称</th><th class="usercol">userA</th><th class="usercol">userB</th><th>prompt</th><th>断言</th>';
    if (n) {
      grid.innerHTML = `<table class="records ${tc ? '' : 'ow'}"><thead><tr>${cols}</tr></thead>
        <tbody>${view.map(i => resultRow(s, i)).join('')}</tbody></table>`;
    } else if (b.rows.length) {
      grid.innerHTML = blank('search','没有匹配的结果','请调整搜索条件或筛选范围。',btn('clear','清除筛选','','linky'));
    } else if (b.active) {
      grid.innerHTML = blank('saved','正在等待第一批结果','通过校验并保存后，记录会自动显示在这里。');
    } else if (b.status !== 'idle') {
      grid.innerHTML = blank('file','当前批次没有可显示的记录','可在运行日志中查看详情。',btn('logs','查看日志','','linky'));
    } else {
      grid.innerHTML = blank(tc ? 'stack' : 'chat', tc ? '暂无题目' : '暂无提示词', '配置好左侧选项后，点击「开始生成」。');
    }
    paginate(b, n, pages);
    detail(s);
  }

  function imageStatus(r) {
    const status = r.imageStatus || r.textImageStatus;
    if (!status) return '';
    return ({pending:'待处理', in_progress:'生成中', success:'成功', failed:'失败', rejected:'已拒绝'})[status] || status;
  }

  function detail(s) {
    const {tc, b} = s, r = b.rows[b.focus];
    const full = Boolean(r);
    const more = btn('full', '全文', 'book', 'btn slim', disabled(!full));
    const copy = btn('copy', `<span class="copytext">复制${tc ? '题目' : '提示词'}</span>`, 'copy', 'btn slim',
      `aria-label="复制选中内容" ${disabled(!full)}`);
    const related = btn('strategy', '生成变种', 'wand', 'btn slim', disabled(!canUseRows(b) || ui.busy()));
    const source = r?.sourceUrl ?
      btn('source', `${esc(r.sourceName || '打开来源')}${icon('link', 'sm')}`, '', 'linky', disabled(!canUseRows(b)))
      : esc(r?.sourceName || '');
    const info = r && imageStatus(r) ? `图片${esc(imageStatus(r))}` : '';
    const title = tc ? '题目与原文对照' : '提示词详情';
    $('#detail').innerHTML = `<div class="between"><h3>${title}<span class="seq">${full ? '#' + esc(pad(r.seq ?? b.focus+1)) : ''}</span></h3>
        <div class="actionset">${more}${copy}${related}</div></div>
      ${full ? `<div class="detailgrid">
        <div class="half"><div class="smalltitle">${icon(tc ? 'file' : 'chat')}${tc ? '生成题目' : 'prompt'}</div>
          <p>${esc(rowText(s,r))}</p><div class="meta">${riskTag(r)}<span class="truncate">${esc(r.category || r.riskName)}</span></div></div>
        <div class="half"><div class="smalltitle">${icon('book')}${tc ? '依据原文' : '断言'}</div>
          <p>${esc(r.evidenceText || r.assertion || '—')}</p><div class="meta">${tc ? source + info : '双击单元格复制，点「全文」查看所有字段'}</div></div>
      </div>` : '<div class="gen-empty-detail muted">选择一条结果查看详情</div>'}`;
  }

  function fullText(s) {
    const {b, tc} = s, r = b.rows[b.focus];
    if (!r) return;
    const labels = ['风险编号','风险名称','userA','userB','prompt','断言'];
    const fields = tc ? [
      ['题目',r.question],['题型',r.questionType === 'image' ? '图片生成题' : '文本对话题'],['输出语言',langLabel(r.language)],
      ['风险小类', [r.sceneCode,r.riskId,r.category].join(' ')],['来源名称',r.sourceName],['来源网址',r.sourceUrl],
      ['图片状态',imageStatus(r)],['图片路径',r.imagePath || r.textImagePath],
      ['图片原因',r.imageError || r.textImageError],['依据原文',r.evidenceText]
    ] : columns.map((k,i) => [labels[i],r[k]]);
    const body = fields.map(([key, value], i) => {
      if (tc && !value) return '';
      return `<div><div class="between"><h3>${key}</h3>${value ? btn(`copyfield:${i}`,'复制','copy','linky') : ''}</div>
        <p class="gen-full-text" data-gen-field="${i}">${esc(value || '—')}</p></div>`;
    });
    ui.modal(`${tc ? '题目与原文' : '提示词详情'} #${b.focus + 1}`, body.join(''), btn('close','关闭'), true);
  }

  function selectRow(s, tr) {
    if (!tr || !$('#table')?.contains(tr)) return;
    const old = $('#table tr.picked');
    if (old === tr) return;
    if (old) {old.classList.remove('picked'); old.setAttribute('aria-selected','false');}
    tr.classList.add('picked');
    tr.setAttribute('aria-selected','true');
    s.b.focus = Number(tr.dataset.row);
    detail(s);
  }

  function log(b, message, level = 'info', timestamp) {
    if (!message) return;
    const timestr = new Date(timestamp || Date.now()).toLocaleTimeString('zh-CN', {hour12:false});
    const warning = level === 'error' || level === 'warn';
    const caption = level === 'error' ? '错误' : warning ? '提示' : '信息';
    b.logs.push(`<div><time>${esc(timestr)}</time><span class="tag" data-c="${warning ? 4 : 3}">${caption}</span>
      <span>${esc(message)}</span></div>`);
    if (b.logs.length > 500) {
      b.logs.shift();
      b.dropped++;
    }
  }

  // 部分记录随保存事件到达。正式批次完成后，重新采用最终文件的排序及图片状态。
  function finish(s, event, history = false) {
    const b = s.b;
    const d = event.summary || {};
    const rows = s.tc ? d.questions : d.records;
    b.active = b.stopping = false;
    b.history = history;
    b.ended = Date.now();
    b.details = {...d, batchId:d.batchId || b.details.batchId};
    b.status = event.cancelled ? 'cancelled' : (!event.ok ? 'failed' : d.status || 'completed');
    if (Array.isArray(rows) && (rows.length || !b.rows.length)) {
      // 六列数据在完成时按风险轮转。已选行需按内容定位，不能复用到达顺序中的下标。
      const selected = b.rows[b.focus];
      if (!s.tc && selected) {
        b.focus = rows.findIndex(row => columns.every(k => row[k] === selected[k]));
      }
      b.rows = rows;
    }
    b.saved = b.rows.length || countOf(d.recordCount) || countOf(d.questionCount) || countOf(event.recoveryCount);
    b.total = b.total || countOf(d.params?.total) || b.saved;
    b.phase = '';
    const partial = event.cancelled || b.status === 'failed';
    b.error = [event.error || d.error, d.exportError && `Excel 导出失败，${d.exportError}`,
      partial && (b.saved || event.recoveryCount) ? '可通过「找回未完成结果」导出已保存记录。' : ''
    ].filter(Boolean).join(' ');
    if (!history) {
      if (b.error) log(b, b.error, b.status === 'failed' ? 'error' : 'warn');
      for (const row of d.shortage || []) {
        log(b, `${row.riskId} ${langLabel(row.language)} 未满足配额，实际 ${row.generated} / ${row.target}。`, 'warn');
      }
      log(b, `${statusText[b.status] || '任务结束'}，已保存 ${b.saved} 条。`);
    }
    indexRows(s);
    if (visible(s)) render(s.page);
  }

  function load(page, summary) {
    const s = state(page);
    s.b = batch();
    finish(s, {ok:true, summary}, true);
  }

  function handle(event) {
    if (!selectors.includes(event.page)) return;
    const s = state(event.page);
    if (event.stage === 'started') {
      s.pending = false;
      s.b = {...batch(), active:true, started:Date.now(), total:countOf(event.total), status:'running'};
      log(s.b, `生成任务已启动，目标 ${event.total} 条。`);
      if (visible(s)) render(s.page);
      return;
    }
    const b = s.b;
    if (event.stage === '_done') {
      if (event.kind === 'generate') finish(s, event);
      return;
    }
    if (!b.active) return;
    if (event.stage === 'saved') {
      const start = b.rows.length;
      for (const row of event.rows || []) b.rows.push(row);
      b.saved = countOf(event.count) || b.rows.length;
      if (event.batchId) b.details.batchId = event.batchId;
      if (countOf(event.total)) b.total = event.total;
      indexRows(s, start);
      log(b, `已保存 ${b.saved} / ${b.total} 条。`);
    } else {
      log(b, event.message, event.level, event.ts);
      if (event.stage === 'image' || event.stage === 'text_image') b.phase = event.message || '';
    }
    if (!visible(s)) return;
    // 同一帧内合并日志和进度事件，保留正在查看的行与输入焦点。
    if (event.stage === 'saved') b.rowsChanged = true;
    if (b.frame) return;
    b.frame = requestAnimationFrame(() => {
      b.frame = 0;
      if (!visible(s) || s.b !== b || !b.active) return;
      summary(s);
      if (b.logTab || b.rowsChanged) draw(s, false, true);
      b.rowsChanged = false;
    });
  }

  function render(page) {
    const s = state(page);
    syncChoices(s);
    $('#page').innerHTML = `<div class="workspace gen-workspace" data-page="${page}">
      <section class="card config" id="config"></section>
      <div id="work">
        <section class="card snapshot" id="summary"></section>
        <section class="card result">
          <div class="resulthead" id="tools"></div>
          <div class="tablearea" id="table"></div>
          <div class="pager" id="pager"></div>
        </section>
        <section class="card detail" id="detail"></section>
      </div></div>`;
    const grid = $('#table'), viewed = s.b;
    grid.addEventListener('scroll', () => {
      if (!viewed.logTab || !grid.isConnected) return;
      // 停在末尾才跟随新日志。用户向上翻阅时，切页或刷新保留当前位置。
      viewed.logTop = grid.scrollHeight - grid.scrollTop - grid.clientHeight < 20 ? null : grid.scrollTop;
    });
    config(s);
    summary(s);
    tools(s);
    detail(s);
    draw(s, true);
  }

  async function click(s, key) {
    const [action,x,y] = key.split(':');
    const {b,c} = s;
    switch(action) {
      case 'close': picker = null; ui.close(); break;
      case 'reset': s.c = defaults(s.page); config(s); break;
      case 'pick': choose(s,x); break;
      case 'mark':
        for (const el of $$('#popup [data-choice]')) if (el.dataset.groupLang === x) el.checked = y === '1';
        chosenCount();
        break;
      case 'apply': applyChoices(); break;
      case 'all': {
        const ids = riskIds(s.page);
        c.selected = new Set(ids.length === c.selected.size ? [] : ids);
        config(s);
        break;
      }
      case 'mode': c.mode = x; config(s); break;
      case 'step': {
        const current = Number(c[x]) || 0;
        const max = x === 'percent' ? 100 : s.tc ? Number.MAX_SAFE_INTEGER : 1000;
        c[x] = String(Math.min(max, Math.max(x === 'percent' ? 0 : 1, Math.trunc(current)+Number(y))));
        $('#gen-' + x).value = c[x];
        estimate(s);
        break;
      }
      case 'start': await start(s); break;
      case 'stop':
        if (!b.active || b.stopping) return;
        b.stopping = true;
        config(s);
        try {await ui.stop();}
        catch (error) {
          b.stopping = false;
          if (visible(s)) config(s);
          throw error;
        }
        break;
      case 'results': case 'logs':
        b.logTab = action === 'logs';
        tools(s);
        draw(s, true);
        break;
      case 'page': b.pageNo = Number(x); draw(s); break;
      case 'clear':
        b.query = b.filter = '';
        b.pageNo = 1;
        indexRows(s);
        tools(s);
        draw(s);
        break;
      case 'folder': await ui.call('open', {page:s.page, type:'folder'}); break;
      case 'source': await ui.call('open', {page:s.page, type:'source', index:b.focus}); break;
      case 'files': fileMenu(s); break;
      case 'file': ui.close(); await ui.call('open', {page:s.page,type:x}); break;
      case 'strategy': await ui.call('strategy',{page:s.page}); break;
      case 'full': fullText(s); break;
      case 'copy': await ui.copy(rowText(s,b.rows[b.focus])); break;
      case 'copyfield': await ui.copy($(`[data-gen-field="${x}"]`).textContent); break;
    }
  }

  const report = err => ui.toast(err.message || String(err));
  function current() {
    const page = window.ui?.current?.();
    return selectors.includes(page) && visible(state(page)) ? state(page) : null;
  }
  document.addEventListener('click', event => {
    const s = current();
    if (!s) return;
    const button = event.target.closest('[data-gen]');
    if (button && !button.disabled) click(s,button.dataset.gen).catch(report);
    else selectRow(s,event.target.closest('#table [data-row]'));
  });
  document.addEventListener('dblclick', event => {
    const s = current();
    const cell = event.target.closest('#table .records td');
    if (!s || !cell) return;
    const i = Number(cell.parentElement.dataset.row);
    const text = cellValues(s,i)[cell.cellIndex];
    if (text) Promise.resolve(ui.copy(String(text))).catch(report);
  });
  document.addEventListener('keydown', event => {
    const s = current();
    if (!s || event.key !== 'Enter') return;
    const row = event.target.closest('#table [data-row]');
    if (row) selectRow(s,row);
  });

  document.addEventListener('input', event => {
    const s = current();
    if (!s) return;
    const el = event.target, name = el.dataset.field;
    if (el.closest('#config') && ['count','percent'].includes(name)) {
      s.c[name] = el.value;
      estimate(s);
    }
    if (el.id === 'gen-query') {
      const b = s.b;
      b.query = el.value;
      b.pageNo = 1;
      indexRows(s);
      draw(s);
    }
  });

  document.addEventListener('change', event => {
    const s = current();
    if (!s) return;
    const el = event.target, attr = el.dataset;
    if (el.matches('#popup [data-choice]')) return chosenCount();
    if (el.id === 'gen-filter') {
      s.b.filter = el.value;
      s.b.pageNo = 1;
      indexRows(s);
      return draw(s);
    }
    if (!el.closest('#config')) return;
    if (attr.field === 'images') s.c.images = el.checked;
    if (attr.field === 'language') s.c.language = el.value;
    if (attr.scene != null || attr.risk != null) {
      const ids = attr.scene != null ? sceneIds(groupList()[+attr.scene]) : [riskIds(s.page)[+attr.risk]];
      for (const id of ids) {
        if (el.checked) s.c.selected.add(id);
        else s.c.selected.delete(id);
      }
      config(s);
      const selector = attr.scene != null ? `[data-scene="${attr.scene}"]` : `[data-risk="${attr.risk}"]`;
      $('#config ' + selector)?.focus({preventScroll:true});
    }
  });
  let resizeTimer;
  window.addEventListener('resize', () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      const s = current();
      if (s) draw(s, true);
    }, 90);
  });
  setInterval(() => {
    const s = current();
    if (s?.b.active && $('#summary .duration')) $('#summary .duration').textContent = runtime(s.b);
  }, 1000);

  window.GeneratorPage = {render, handle, load};
})();
