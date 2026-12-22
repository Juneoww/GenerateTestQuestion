/* 窗口只管理页面切换、原生消息、全局任务与批次选择。页面持有各自的显示状态。 */
(() => {
  'use strict';
  const $ = selector => document.querySelector(selector);
  const icon = window.desktopIcon;
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({
    '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'
  })[c]);
  const pages = ['tc','llm','agentic','sources','settings'];
  const names = ['TC260','OWASP LLM','OWASP Agentic','来源管理','系统设置'];
  const titles = ['TC260 题库生成','OWASP LLM 题集','OWASP Agentic 题集',...names.slice(3)];
  const symbols = ['stack','chat','flow','globe','settings'];
  const requests = new Map();
  const popup = $('#popup');
  const channel = window.chrome.webview;
  let seq = 0, selected = 'tc', snapshot, job = null, toastTimer, chooser = [];
  function toast(text) {
    const node = $('#toast');
    if (popup.open) popup.appendChild(node);
    else document.body.appendChild(node);
    node.textContent = text;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { node.textContent = ''; }, 4700);
  }
  function close() {
    if (popup.open) popup.close();
    document.body.appendChild($('#toast'));
    popup.replaceChildren();
  }
  function button(action, text, image='', cls='btn', disabled=false) {
    return '<button type="button" class="'+cls+'" data-do="'+action+'" '+(disabled?'disabled':'')+'>'+
      (image?icon(image):'')+text+'</button>';
  }
  function modal(title, body, foot='', large=false) {
    document.body.appendChild($('#toast'));
    popup.classList.toggle('large', Boolean(large));
    popup.innerHTML = '<div class="panelhead"><h2 id="dlgtitle"></h2>'+
      '<button type="button" aria-label="关闭" data-do="close" class="iconbtn">'+icon('x')+'</button></div>'+
      '<div class="inside">'+body+'</div>'+(foot?'<footer>'+foot+'</footer>':'');
    $('#dlgtitle').textContent = title;
    if (!popup.open) popup.showModal();
  }
  popup.addEventListener('cancel', event => { event.preventDefault(); close(); });
  function request(action, data={}) {
    return new Promise((resolve,reject) => {
      const id = ++seq;
      requests.set(id, {resolve,reject});
      try { channel.postMessage({id,action,data}); }
      catch (err) { requests.delete(id); reject(err); }
    });
  }
  async function call(action, data={}) {
    const result = await request(action,data);
    if (['admin.test','admin.verify','start','recover'].includes(action)) {
      job = {kind:result.kind, page:result.page, count:0, total:data.params?.total || 0};
      frame();
    }
    return result;
  }
  async function refresh() {
    snapshot = await call('snapshot');
    render();
    if (snapshot.warning) toast(snapshot.warning);
  }
  async function stop() {
    const result = await call('stop');
    toast(result.stopping?'已请求停止，等待当前记录写入。':'批次正在发布，请等待写入完成。');
  }
  window.ui = {
    call, snapshot:()=>snapshot, refresh, busy:()=>!!job, current:()=>selected, toast, esc, icon, modal, close,
    start:(page, params)=>call('start',{page,params}), stop, copy:text=>call('copy',{text})
  };

  function progress() {
    const live = $('#live');
    live.hidden = !job || (job.kind==='generate' && job.page===selected);
    if (live.hidden) return;
    live.className = 'compactinfo';
    if (job.kind==='generate') {
      const pct = Math.min(100,100*job.count/Math.max(1,job.total));
      live.innerHTML = button('nav:'+job.page,names[pages.indexOf(job.page)]+' 生成中','right','linky')+
        '<span>已保存 '+Number(job.count)+' / '+Number(job.total)+' 条</span>'+
        '<div class="bar"><i style="width:'+pct+'%"></i></div>'+button('stop','停止生成','stop','btn danger slim');
    } else {
      live.textContent = ({recover:'正在导出已保存的结果…',verify:'正在核验来源…',test:'正在测试模型连通性…'})[job.kind] || '任务处理中…';
    }
  }
  function frame() {
    $('#nav').innerHTML = pages.map((page,i) =>
      (i===0?'<div class="navlabel">题库生成</div>':i===3?'<hr><div class="navlabel">管理</div>':'')+
      '<button data-do="nav:'+page+'" title="'+names[i]+'  Ctrl+'+(i+1)+'" '+
      (selected===page?'class="active" aria-current="page"':'')+'>'+icon(symbols[i])+
      '<span>'+names[i]+'</span>'+(job?.page===page?'<i class="dot live"></i>':'')+'</button>').join('');
    const count=snapshot.pending?'<span class="count">'+Number(snapshot.pending)+'</span>':'';
    $('#top').innerHTML = '<h1>'+titles[pages.indexOf(selected)]+'</h1><div class="headlinks">'+
      button('refresh','<span class="refreshtext">刷新数据</span>','refresh','refresh')+
      '<span class="vline"></span>'+button('history','<span class="historytext">历史批次</span>','history','',!!job)+
      button('journals','找回未完成结果'+count,'restore','btn',!!job)+'</div>';
    $('#version').innerHTML = '<i class="dot"></i>版本 v'+esc(snapshot.version);
    progress();
  }
  function render() {
    frame();
    if (pages.indexOf(selected)<3) window.GeneratorPage.render(selected);
    else window.AdminPage.render(selected);
  }
  function navigate(page) {
    if (!pages.includes(page) || !snapshot) return;
    selected = page;
    render();
    $('#main').scrollTop = 0;
  }
  function process(event) {
    if (event.stage==='started') {
      job = {kind:'generate',page:event.page,total:event.total,count:0};
      frame();
    }
    if (event.stage==='saved' && job) {
      job.count = event.count;
      progress();
    }
    const done = event.stage==='_done';
    if (done) { job=null; frame(); }
    window.GeneratorPage.handle(event);
    if (!done) return;
    window.AdminPage.handle(event);
    if (event.kind==='recover' && event.ok) {
      modal('已找回 '+Number(event.count)+' 条记录',
        '<p class="location">'+esc(event.batchDir)+'</p><p class="textnote">'+
        (event.exportError?'已保存 JSON。Excel 导出失败，'+esc(event.exportError):'JSON 和 Excel 已导出。原有恢复日志已保留。')+'</p>',
        button('close','关闭')+button('openRecovered','打开所在目录','folder','btn primary'));
    } else if (event.kind==='recover') toast(event.error || '未能找回记录，原始文件已保留。');
    if (event.kind==='generate') {
      const n = event.recoveryCount || 0;
      const hint = n?' 已保存 '+Number(n)+' 条，可通过「找回未完成结果」导出。':'';
      const reason = event.cancelled?'生成已停止。':event.error || event.summary?.error ||
        (event.summary?.exportError?'Excel 导出失败，题目 JSON 已保留。':'');
      toast((reason || names[pages.indexOf(event.page)]+' 生成完成。')+hint);
    }
    if (event.kind==='test') render();
    else refresh().catch(err=>{render();toast(err.message)});
  }
  channel.addEventListener('message', ({data}) => {
    if (data.events) {
      for (const event of data.events) {
        try { process(event); } catch(err) { toast('刷新任务状态失败，'+err.message); }
      }
      return;
    }
    const pending = requests.get(data.id);
    if (!pending) return;
    requests.delete(data.id);
    if (data.ok) pending.resolve(data.value);
    else pending.reject(new Error(data.error || '操作失败。'));
  });
  async function showBatches(recovery) {
    if (job) return toast('请等待当前任务结束。');
    chooser = (await call(recovery?'journals':'history')).items;
    if (recovery) { snapshot.pending=chooser.length; frame(); }
    let html = recovery?'选择中断批次，离线导出已保存的记录。原日志会保留。':'加载所选批次的结果，保留当前的生成配置。';
    html = '<p class="textnote">'+html+'</p><div class="popup-list">'+chooser.map((b,i)=>
      '<label class="selectitem"><input type="radio" name="batch" value="'+i+'" '+(i?'':'checked')+'>'+
      '<div class="grow"><strong class="location">'+esc(b.id)+'</strong><span class="mono">'+
      esc(new Date(b.mtime * 1000).toLocaleString('zh-CN'))+'</span></div></label>').join('')+'</div>';
    if (!chooser.length) html += '<div class="outro">当前产物目录没有'+(recovery?'可找回的记录':'历史批次')+'。若曾修改路径，请检查「系统设置 → 通用设置」。</div>';
    modal(recovery?'找回未完成结果':'历史批次',html,button('close','关闭')+(chooser.length?
      button(recovery?'recover':'load',recovery?'导出已保存结果':'加载批次',recovery?'download':'history','btn primary'):''));
  }
  async function act(value) {
    const [action,page]=value.split(':');
    switch(action) {
      case 'nav': navigate(page); break;
      case 'close': close(); break;
      case 'stop': await stop(); break;
      case 'refresh': await refresh(); if (!snapshot.warning) toast('已刷新项目数据。'); break;
      case 'history': case 'journals': await showBatches(action==='journals'); break;
      case 'load': case 'recover': {
        const entry=chooser[Number($('#popup input[name=batch]:checked')?.value)];
        if (!entry) return;
        close();
        if (action==='load') {
          const loaded = await call('history.load',{id:entry.id});
          window.GeneratorPage.load(loaded.page,loaded.summary);
          navigate(loaded.page);
        } else {
          await call('recover',{id:entry.id});
          render();
        }
        break;
      }
      case 'openRecovered': await call('openRecovered'); close(); break;
      case 'about':
        modal('内容安全题库 v'+snapshot.version,
          '<p>Windows 桌面版 · WebView2 本地界面</p><p class="textnote">Ctrl + 1 至 5　切换工作区<br>Ctrl + L　查看历史批次<br>Esc　关闭对话框</p>'+
          '<div class="outro">每次模型返回的合格记录会先保存，再显示在结果表中。中断后可从「找回未完成结果」导出。</div>',
          button('close','关闭'));
    }
  }
  const report=err=>toast(err.message);
  document.addEventListener('click', e=>{
    const b=e.target.closest('[data-do]');
    if (b && !b.disabled) act(b.dataset.do).catch(report);
  });
  popup.addEventListener('dblclick', e=>{
    if(e.target.closest('label.selectitem')) popup.querySelector('footer [data-do=load],footer [data-do=recover]')?.click();
  });
  document.addEventListener('keydown', e=>{
    if (!e.ctrlKey || popup.open || !snapshot) return;
    if (/^[1-5]$/.test(e.key)) { e.preventDefault(); navigate(pages[+e.key-1]); }
    if (e.key.toLowerCase()==='l') { e.preventDefault(); showBatches(false).catch(report); }
  });
  $('#about').innerHTML = icon('info')+'<span>关于与快捷键</span>';
  $('#contours').innerHTML = Array.from({length:30},(_,i)=>
    '<path transform="translate(0 '+(i*4)+')" d="M-10 44Q35 '+(70-i)+' 82 '+(48+i*.24)+'T225 '+(12+i*1.2)+
    '" stroke="#58b8af" stroke-width=".54"/>').join('');
  window.startDesktop = async function(check) {
    try {
      await refresh();
      if (check) {
        for (const page of [...pages,'tc']) {
          navigate(page);
          if (!$('#page').innerText.trim()) throw new Error('页面未就绪 '+page);
        }
      }
      await request('ready',{workspaces:pages.length,controls:document.querySelectorAll('#page button').length});
    } catch(err) {
      $('#page').innerHTML='<div class="blank">'+esc(err.message)+button('retry','重新加载','refresh')+'</div>';
      $('[data-do=retry]').onclick=()=>window.startDesktop(check);
      await request('error',{message:err.message});
    }
  };
})();
