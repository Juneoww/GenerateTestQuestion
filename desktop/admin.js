/* 来源管理和设置共用主窗口的任务状态。未提交的修改仅存当前窗口内存。 */
(() => {
  'use strict';
  const $ = s => document.querySelector(s);
  const ui = () => window.ui;
  const esc = value => ui().esc(String(value ?? ''));
  const busy = () => pending || ui().busy();
  const button = (name, title, icon = '', cls = 'btn', disabled = false) =>
    `<button type="button" class="${cls}" data-admin="${name}" ${disabled ? 'disabled' : ''}>
       ${icon ? ui().icon(icon) : ''}${title}
     </button>`;
  const options = (items, current) => items.map(([value, name]) =>
    `<option value="${esc(value)}" ${value === current ? 'selected' : ''}>${esc(name)}</option>`).join('');
  const selected = new Set();
  const statusNames = {ready: '可用', pending: '待核验', disabled: '已停用', failed: '核验失败'};
  const statusColors = {ready: 3, pending: 4, disabled: 0, failed: 1};
  const tabs = ['文字模型', '文生图模型', '通用设置', '文字图片'];
  const draft = {};
  const clear = new Set();
  const feedback = {};
  let pending = false, tab = 0, query = '', status = '', background = null;
  let filtered = [];
  const sources = () => ui().snapshot().sources;
  const settings = () => ui().snapshot().settings;
  const fieldValue = key => draft[key] ?? settings()[key] ?? '';
  const isDirty = () => Object.keys(draft).length > 0 || clear.size > 0 || !!background;

  function renderSources() {
    const available = new Set(sources().map(s => s.sourceId));
    for (const id of selected) if (!available.has(id)) selected.delete(id);
    const ready = sources().filter(s => s.status === 'ready').length;
    const scroll = $('#adm-source-grid')?.scrollTop ?? 0;
    $('#page').innerHTML = `<section class="card manager adm-sources">
      <div class="panelhead">
        <h2>素材网站 <small class="muted">${ready} / ${available.size} 个可用</small></h2>
        <div class="actionset">
          ${button('list', '网站名单', 'file')}
          ${button('toggle', '停用 / 启用')}
          ${button('verify', '核验选中', 'check')}
          ${button('verify-all', '核验全部', 'refresh', 'btn', busy() || !available.size)}
          ${button('add', '新增站点', 'plus', 'btn primary')}
        </div>
      </div>
      <div class="between adm-filters">
        <div class="row">
          <label class="search">${ui().icon('search')}<input type="search" id="adm-query" value="${esc(query)}" placeholder="搜索名称或来源 ID" aria-label="搜索名称或来源 ID"></label>
          <select id="adm-status" class="filter" aria-label="筛选核验状态">
            ${options([['', '全部状态'], ...Object.entries(statusNames)], status)}
          </select>
        </div>
        <span class="textnote">通过核验的站点可用于 TC260 出题</span>
      </div>
      <div class="tablearea" id="adm-source-grid">
        <table class="sourcetable">
          <thead><tr>
            <th><input type="checkbox" id="adm-all" aria-label="全选当前列表"></th>
            <th>网站名称 / 来源 ID</th><th>语言</th><th>方式 / 引擎</th><th>状态</th>
            <th>最近核验</th><th>备注</th><th>操作</th>
          </tr></thead>
          <tbody id="adm-rows"></tbody>
        </table>
      </div>
      <div class="pager"><span id="adm-count"></span><span class="row">
        <span id="adm-checked"></span>${button('deselect', '清空选择', '', 'linky')}
      </span></div>
    </section>`;
    drawRows();
    $('#adm-source-grid').scrollTop = scroll;
  }

  function drawRows() {
    const keyword = query.trim().toLowerCase();
    filtered = sources().filter(s => (!status || status === s.status) &&
      `${s.name} ${s.sourceId}`.toLowerCase().includes(keyword));
    $('#adm-rows').innerHTML = filtered.map((s, index) => `
      <tr>
        <td><input type="checkbox" data-site="${index}" aria-label="选择${esc(s.name)}" ${selected.has(s.sourceId) ? 'checked' : ''}></td>
        <td title="${esc(s.name)} · ${esc(s.url)}"><b>${esc(s.name)}</b><small>${esc(s.sourceId)}</small></td>
        <td>${s.language === 'en' ? '英文' : '中文'}</td>
        <td>${esc(s.method)}<small>${esc(s.engine)}</small></td>
        <td><span class="tag" data-c="${statusColors[s.status] ?? 0}">${esc(statusNames[s.status] || s.status)}</span></td>
        <td>${esc(s.lastCheckedAt || '—')}</td>
        <td title="${esc(s.note)}">${esc(s.note || '—')}</td>
        <td>${button('toggle-' + index, s.status === 'disabled' ? '启用' : '停用', '', 'linky')}</td>
      </tr>`).join('') || '<tr><td colspan="8" class="adm-empty">没有符合条件的站点。</td></tr>';
    $('#adm-count').textContent = `共 ${filtered.length} 个站点`;
    updateSelection();
  }

  function updateSelection() {
    const partial = filtered.filter(s => selected.has(s.sourceId)).length;
    $('#adm-all').disabled = !filtered.length;
    $('#adm-all').checked = !!filtered.length && partial === filtered.length;
    $('#adm-all').indeterminate = !!partial && partial < filtered.length;
    $('#adm-checked').textContent = `已选 ${selected.size} 个`;
    $('[data-admin=deselect]').disabled = !selected.size;
    $('[data-admin=toggle]').disabled = !selected.size;
    $('[data-admin=verify]').disabled = busy() || !sources().some(s => s.status !== 'disabled' && selected.has(s.sourceId));
    $('[data-admin=verify-all]').disabled = busy() || !sources().some(s => s.status !== 'disabled');
  }

  function addSource() {
    const input = (name, title, placeholder, required) => `<label>${title}
      <input name="${name}" type="text" placeholder="${placeholder}" ${required ? 'required' : ''}></label>`;
    const select = (name, title, entries) =>
      `<label>${title}<select name="${name}">${options(entries)}</select></label>`;
    ui().modal('新增站点', `<form id="adm-add" class="fields adm-add" autocomplete="off">
      <div class="pair">
        ${input('sourceId', '来源 ID', '唯一标识，用作目录名', true)}
        ${input('name', '网站名称', '输入网站名称', true)}
      </div>
      ${input('url', '入口 URL', 'https://', true)}
      ${input('listUrlTemplate', '列表 URL 模板（可选）', '使用 {num} 翻页，留空则读取入口 URL')}
      ${input('itemPattern', '条目正则', '从列表中提取同域详情链接', true)}
      ${input('itemUrlBase', '详情 URL 前缀（可选）', '用于拼接相对地址，留空则使用入口 URL')}
      <div class="adm-three">
        ${select('language', '语言', [['zh', '中文'], ['en', '英文']])}
        ${select('method', '方式', [['html', 'HTML'], ['json', 'JSON']])}
        ${select('engine', '引擎', [['fetcher', 'fetcher'], ['stealthy', 'stealthy']])}
      </div>
      <p class="textnote">地址需使用 HTTPS 协议和 443 端口。保存后请核验新站点。</p>
      <p class="adm-error" id="adm-source-error" role="alert"></p>
    </form>`, button('cancel', '取消') +
    '<button type="submit" form="adm-add" class="btn primary">保存为待核验</button>', true);
    $('#adm-add').addEventListener('submit', async e => {
      e.preventDefault();
      if (pending) return;
      const submit = e.submitter;
      if (submit) submit.disabled = true;
      const form = e.currentTarget;
      pending = true;
      try {
        await ui().call('admin.add', Object.fromEntries(new FormData(form)));
        if (form.isConnected) ui().close();
        await ui().refresh();
        ui().toast('已新增站点，请核验后再使用。');
      } catch (error) {
        const note = form.querySelector('#adm-source-error');
        if (note.isConnected) note.textContent = error.message;
        else ui().toast(error.message);
      } finally {
        pending = false;
        if (submit) submit.disabled = false;
        updateButtons();
      }
    });
  }

  function field(key, label, hint = '', step = '') {
    const value = esc(fieldValue(key));
    const type = step ? `type="number" step="${step}" min="${['maxQuestionsPerItem', 'responseLimitMiB'].includes(key) ? 1 : 0}"` : 'type="text"';
    return `<label>${label}<input data-pref="${key}" id="adm-${key}" ${type} value="${value}" placeholder="${esc(hint)}"></label>`;
  }

  function keyField(key, present) {
    const erase = clear.has(key);
    const hint = erase ? '保存后清除密钥' : present ? '已配置，留空保留现有密钥' : '输入密钥，接口无需鉴权时可留空';
    return `<div class="adm-secret">
      <label>API Key<input type="password" id="adm-${key}" data-pref="${key}" autocomplete="new-password" placeholder="${hint}" ${erase ? 'disabled' : ''}></label>
      ${present ? `<label class="adm-clear"><input type="checkbox" data-erase="${key}" ${erase ? 'checked' : ''}>清除已保存密钥</label>` : ''}
    </div>`;
  }

  function modelFields(image) {
    const url = image ? 'imageBaseUrl' : 'baseUrl';
    return `<div class="adm-endpoint">
      ${field(url, '接口地址（含版本号）', 'https://…/v1')}
      ${field(image ? 'imageModel' : 'model', '模型名', '输入服务商提供的模型名称')}
    </div>
    ${image ? keyField('imageApiKey', settings().hasImageApiKey) : keyField('apiKey', settings().hasApiKey)}
    <div class="pair">
      ${field(image ? 'imageTimeoutSeconds' : 'timeoutSeconds', '接口超时（秒）', '', '1')}
      ${field(image ? 'imageRetries' : 'retries', image ? '生图重试次数' : '出题重试次数', '', '1')}
      ${image ? '' : field('temperature', '温度', '', 'any') + field('maxQuestionsPerItem', '单次请求最多生成条数', '', '1')}
    </div>
    <p class="outro">${image ? '文生图模型单独配置。测试连通将生成一张图片，可能产生费用。' :
      '三个题库共用文字模型。测试连通使用当前填写的参数，保存后用于生成。'}</p>`;
  }

  function generalFields() {
    return `<div class="adm-browse">${field('outputDir', '产物存放路径', '默认保存在程序目录下的 data\\output')}
       ${button('folder', '浏览', 'folder')}</div>
      <p class="textnote">变更路径后，历史批次和未完成结果会从新目录读取，原文件保留在原目录。</p>
      <div class="adm-three">
        ${field('crawlDelayMs', '爬取请求间隔（毫秒）', '', '1')}
        ${field('requestTimeoutSeconds', '爬取超时（秒）', '', '1')}
        ${field('responseLimitMiB', '单次响应上限（MiB）', '', '1')}
      </div>`;
  }

  function pictureFields() {
    const sizes = settings().textImageSizes.map(value => [value, value.replace('x', ' × ')]);
    const saved = settings().hasBackground && !background;
    const name = background?.name || (saved ? '已保存背景' : '白色背景');
    return `<label>图片尺寸（像素）<select id="adm-size" data-pref="textImageSize">
        ${options(sizes, fieldValue('textImageSize'))}</select></label>
      <div class="adm-bg">
        <div class="adm-bg-preview"><img id="adm-preview" alt="背景预览" hidden></div>
        <div class="adm-bg-details">
          <h3>${esc(name)}</h3>
          <p id="adm-bg-note" class="textnote">支持 PNG、JPEG 和 WebP，文件上限 20 MiB。</p>
          <div class="row wrap">${button('background', '选择背景', 'image')}
            ${button('remove', '清除背景', '', 'btn', !(saved || background?.preview))}</div>
        </div>
      </div>
      <p class="outro">文字图片将题目渲染成本地图片。保存设置时会创建背景副本，原文件保持不变。</p>`;
  }

  async function preview() {
    const img = $('#adm-preview');
    if (!img) return;
    try {
      const picture = background || (settings().hasBackground && await ui().call('admin.preview'));
      if (picture?.preview && img.isConnected) {
        img.src = picture.preview;
        img.hidden = false;
      }
    } catch (error) {
      if (img.isConnected) $('#adm-bg-note').textContent = error.message;
    }
  }

  function renderSettings() {
    $('#page').innerHTML = `<section class="card settings adm-settings">
      <div class="tabs">${tabs.map((name, i) =>
        button('tab-' + i, name, '', i === tab ? 'active' : '')).join('')}</div>
      <div class="fields" id="adm-fields">
        ${tab < 2 ? modelFields(tab === 1) : tab === 2 ? generalFields() : pictureFields()}
      </div>
      <div class="actions row wrap">
        ${button('save', '保存设置', 'saved', 'btn primary', pending)}
        ${tab < 2 ? button('test', '测试连通', 'globe', 'btn', busy()) : ''}
        <span class="textnote" id="adm-dirty"></span>
        <span class="adm-feedback" id="adm-feedback" role="status"></span>
      </div></section>`;
    // 新输入的密钥仅在内存和密码框属性中使用，绝不拼入 HTML。
    for (const input of document.querySelectorAll('#adm-fields input[type=password]')) {
      input.value = draft[input.dataset.pref] || '';
    }
    if (tab === 3) preview();
    updateFeedback();
  }

  function updateFeedback() {
    if (!$('#adm-feedback')) return;
    $('#adm-dirty').textContent = isDirty() ? '有未保存的修改' : '';
    $('#adm-feedback').textContent = feedback[tab] || '';
  }

  function updateButtons() {
    if ($('#adm-all')) updateSelection();
    if ($('#adm-fields')) {
      $('[data-admin=save]').disabled = pending;
      if (tab < 2) $('[data-admin=test]').disabled = busy();
      updateFeedback();
    }
  }

  function edits() {
    return {settings: {...draft}, clear: [...clear], background: background?.preview ? 'replace' : background ? 'clear' : 'keep'};
  }

  function resetDraft() {
    for (const key of Object.keys(draft)) delete draft[key];
    clear.clear();
    background = null;
  }

  async function act(action) {
    if (action === 'cancel') return ui().close();
    if (pending) return;
    if (action.startsWith('tab-')) {
      tab = Number(action.slice(4));
      return renderSettings();
    }
    if (action === 'add') return addSource();
    if (action === 'deselect') {
      selected.clear();
      return drawRows();
    }
    if (action === 'test' && tab === 1) {
      return ui().modal('确认测试生图', '<p>将调用文生图模型生成一张测试图片，可能产生费用。是否继续？</p>',
        button('cancel', '取消') + button('image-test', '确认生成', '', 'btn primary'));
    }
    pending = true;
    updateButtons();
    try {
      if (action === 'verify' || action === 'verify-all') {
        await ui().call('admin.verify', action === 'verify-all' ? {all: true} : {ids: [...selected]});
      } else if (action === 'list') {
        await ui().call('admin.list');
      } else if (action.startsWith('toggle')) {
        const ids = action === 'toggle' ? [...selected] : [filtered[Number(action.slice(7))].sourceId];
        await ui().call('admin.toggle', {ids});
        await ui().refresh();
        ui().toast('来源状态已更新。重新启用的站点需要核验。');
      } else if (action === 'folder') {
        const choice = await ui().call('admin.choose', {kind: 'folder'});
        if (choice.path) draft.outputDir = choice.path;
        if ($('#adm-fields')) renderSettings();
      } else if (action === 'background' || action === 'remove') {
        const choice = action === 'remove' ? {name: '白色背景'} : await ui().call('admin.choose', {kind: 'background'});
        if (choice.name) background = choice;
        if ($('#adm-fields')) renderSettings();
      } else if (action === 'save') {
        const editing = $('#adm-fields');
        editing.inert = true;
        try {
          await ui().call('admin.save', edits());
          resetDraft();
          await ui().refresh();
          ui().toast('设置已保存。');
        } finally {
          editing.inert = false;
        }
      } else if (action === 'test' || action === 'image-test') {
        const image = action === 'image-test';
        if (image) ui().close();
        const index = image ? 1 : 0;
        feedback[index] = '正在测试连接…';
        try {
          await ui().call('admin.test', {...edits(), modelKind: image ? 'image' : 'text', confirmed: image});
        } catch (error) {
          feedback[index] = error.message;
          throw error;
        }
      }
    } catch (error) {
      ui().toast(error.message);
    } finally {
      pending = false;
      updateButtons();
    }
  }

  document.addEventListener('click', event => {
    const button = event.target.closest('button[data-admin]');
    if (button && !button.disabled) act(button.dataset.admin);
  });
  document.addEventListener('input', event => {
    const el = event.target;
    if (el.id === 'adm-query') {
      query = el.value;
      drawRows();
    }
    if (el.matches('#adm-fields [data-pref]')) {
      draft[el.dataset.pref] = el.value;
      feedback[tab] = '';
      updateFeedback();
    }
  });
  document.addEventListener('change', event => {
    const el = event.target;
    if (el.id === 'adm-status') {
      status = el.value;
      drawRows();
    } else if (el.id === 'adm-all') {
      for (const s of filtered) el.checked ? selected.add(s.sourceId) : selected.delete(s.sourceId);
      drawRows();
    } else if (el.matches('#adm-rows [data-site]')) {
      const id = filtered[Number(el.dataset.site)].sourceId;
      el.checked ? selected.add(id) : selected.delete(id);
      updateSelection();
    } else if (el.matches('#adm-fields [data-erase]')) {
      const key = el.dataset.erase;
      if (el.checked) {
        delete draft[key];
        clear.add(key);
      } else clear.delete(key);
      renderSettings();
    }
  });

  window.AdminPage = {
    render(page) {
      if (page === 'sources') renderSources();
      if (page === 'settings') renderSettings();
    },
    handle(event) {
      if (event.stage !== '_done') return;
      if (event.kind === 'verify') {
        const result = event.ok ? `核验完成，通过 ${event.passed} / ${event.total} 个站点。` +
          (event.skipped ? `保留了 ${event.skipped} 个已变更站点的最新状态。` : '') : event.error || '核验已停止。';
        ui().toast(result);
      } else if (event.kind === 'test') {
        const result = event.ok ? event.reply + (event.imagePath || '') : event.error || '测试已停止。';
        const index = event.modelKind === 'image' || (!event.modelKind && feedback[1] === '正在测试连接…') ? 1 : 0;
        feedback[index] = result;
        ui().toast(result);
      }
      updateButtons();
    }
  };
})();
