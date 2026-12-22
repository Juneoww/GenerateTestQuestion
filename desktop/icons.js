/* 本地矢量图标，整个应用不从网络下载字体或脚本。 */
window.desktopIcon = (() => {
const sym={
 stack:'M12 3 2 8l10 5 10-5-10-5Zm-10 9 10 5 10-5M2 16l10 5 10-5',
 chat:'M20 14a3 3 0 0 1-3 3H9l-5 4v-4a3 3 0 0 1-2-3V7a3 3 0 0 1 3-3h12a3 3 0 0 1 3 3zM7 9h8M7 13h4',
 flow:'M9 3h6v5H9zM2 16h6v5H2zM16 16h6v5h-6zM12 8v4H5v4m7-4h7v4',
 globe:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M2 12h20M12 2c-6 6-6 14 0 20 6-6 6-14 0-20',
 settings:'M9.5 3 10 1.8h4l.7 2.6 2.1 1.2 2.6-.6 2 3.6-1.9 2v2.8l1.9 2-2 3.6-2.6-.6-2.1 1.2-.7 2.6h-4l-.7-2.6-2.1-1.2-2.6.6-2-3.6 1.9-2v-2.8l-1.9-2 2-3.6 2.6.6L9.3 4.4Z M15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0',
 sliders:'M3 6h4m4 0h10M3 12h10m4 0h4M3 18h4m4 0h10M11 6a2 2 0 1 1-4 0 2 2 0 1 1 4 0m6 6a2 2 0 1 1-4 0 2 2 0 1 1 4 0m-6 6a2 2 0 1 1-4 0 2 2 0 1 1 4 0',
 panels:'M3 4h18v16H3zM9 4v16m0-10h12', refresh:'M20 10a8.4 8.4 0 0 0-14-4L3 9m0-5v5h5M4 14a8.4 8.4 0 0 0 14 4l3-3m0 5v-5h-5',
 history:'M3 11a9 9 0 1 1 2 7M3 5v6h6m3-4v5l3 2',restore:'M4 8a9 9 0 1 1 0 8M3 3v6h6m3-1v8m-3-3 3 3 3-3',
 left:'m15 6-6 6 6 6',right:'m9 6 6 6-6 6',down:'m6 9 6 6 6-6',minus:'M5 12h14',plus:'M5 12h14M12 5v14',x:'m6 6 12 12M18 6 6 18',
 info:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 11v5m0-9v.3',play:'M6 4v16l14-8z',stop:'M5 5h14v14H5z',
 image:'M3 4h18v16H3zM3 17l5-5 4 4 4-6 5 6M10 8.5A1.5 1.5 0 1 1 7 8.5a1.5 1.5 0 1 1 3 0',
 download:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',folder:'M2 6a2 2 0 0 1 2-2h6l3 3h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2zM2 10h20',
 search:'M17 10.5a6.8 6.8 0 1 1-13.6 0 6.8 6.8 0 1 1 13.6 0M15 15l6 6',
 book:'M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14',
 copy:'M9 9h12v12H9zM5 15H3V3h12v2',link:'M14 3h7v7m-1-6L10 14m1-9H4v15h15v-7',
 wand:'m4 20 10-10 3 3L7 23Zm7-7 3 3M5 2v6M2 5h6m10-3v6m-3-3h6m-1 11v5m-2.5-2.5h5',
 check:'m5 12 4 4 10-10',saved:'M3 5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zM7 3v6h9V3m-8 12 3 3 5-5',
 file:'M5 2h9l5 5v15H5zM14 2v6h5m-10 5h6m-6 4h6',table:'M3 4h18v16H3zM3 10h18M3 15h18M9 10v10',database:'M20 6a8 3.5 0 1 1-16 0 8 3.5 0 1 1 16 0M4 6v12c0 5 16 5 16 0V6M4 12c0 5 16 5 16 0'
};
const icon=(key,size='')=>`<svg class="i ${size}" viewBox="0 0 24 24" aria-hidden="true"><path d="${sym[key]}" ${['play','stop'].includes(key)?'fill="currentColor" stroke="none"':''}/></svg>`;
return icon;
})();
