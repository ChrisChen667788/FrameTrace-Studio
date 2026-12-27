'use strict';

const byId = id => document.getElementById(id);
const tabs = [...document.querySelectorAll('[role=tab]')];
const preview = document.querySelector('#preview img');
const video = document.querySelector('video');
const pan = document.querySelector('.pan');
const language = byId('language');
const views = [
  {
    file: 'workbench',
    alt: ['连接法兰的三维视图和尺寸面板', '3D flange with its dimensions panel'],
    caption: ['连接法兰 · 核对 1 号与 5 号孔的 108 mm 中心距。', 'Flange · Check the 108 mm center distance between holes 1 and 5.']
  },
  {
    file: 'timeline',
    alt: ['逆流换热原理的四轨剪辑工作区', 'Four-track heat exchanger timeline'],
    caption: ['逆流换热 · 在同一时码核对镜头、对象、旁白和依据。', 'Check shots, objects, narration and sources at one timecode.']
  },
  {
    file: 'candidates',
    alt: ['三张合成插图的匿名评分面板', 'Blind review of three synthetic illustrations'],
    caption: ['三家同题 · 匿名评审三张合成示例图，分数仅用于演示。', 'Art review · Three anonymous synthetic images. Scores are for illustration only.']
  }
];

let current = 0;
let en = new URL(location.href).searchParams.get('lang') === 'en';
const originalTitle = document.title;
const guide = byId('guide');
const originalGuide = guide.href;
const labels = [...document.querySelectorAll('[data-en]')].map(node => [node, node.textContent]);
const accessible = [...document.querySelectorAll('[data-en-label]')].map(node => [node, node.getAttribute('aria-label')]);
const translate = (zh, english) => en ? english : zh;

function showView(index, focus = false) {
  current = index;
  const view = views[index];
  tabs.forEach((tab, i) => {
    tab.setAttribute('aria-selected', String(i === index));
    tab.tabIndex = i === index ? 0 : -1;
  });
  byId('studio').setAttribute('aria-labelledby', tabs[index].id);
  preview.src = 'assets/' + view.file + '.png';
  preview.alt = translate('放大' + view.alt[0], 'Enlarge ' + view.alt[1]);
  byId('index').textContent = String(index + 1).padStart(2, '0');
  byId('caption').textContent = translate(...view.caption);
  if (focus) tabs[index].focus();
}

function translatePage() {
  document.documentElement.lang = translate('zh-CN', 'en');
  document.title = translate(originalTitle, 'FrameTrace Studio · Engineering visualization');
  labels.forEach(([node, original]) => node.textContent = translate(original, node.dataset.en));
  accessible.forEach(([node, original]) => {
    const label = translate(original, node.dataset.enLabel);
    node.setAttribute('aria-label', label);
    if (node.tagName === 'BUTTON') node.title = label;
  });
  language.textContent = translate('EN', '中文');
  language.lang = translate('en', 'zh-CN');
  language.title = translate('Switch to English', '切换到简体中文');
  language.setAttribute('aria-label', language.title);
  guide.href = translate(originalGuide, 'https://github.com/ChrisChen667788/FrameTrace-Studio/blob/main/README.en.md');
  showView(current);
}
language.addEventListener('click', () => {
  en = !en;
  translatePage();
  const url = new URL(location.href);
  if (en) url.searchParams.set('lang', 'en');
  else url.searchParams.delete('lang');
  if (location.protocol !== 'file:') history.replaceState(null, '', url);
});

tabs.forEach((tab, index) => {
  tab.addEventListener('click', () => showView(index));
  tab.addEventListener('keydown', event => {
    if (event.altKey || event.metaKey || event.ctrlKey) return;
    let next;
    switch (event.key) {
      case 'Home': next = 0; break;
      case 'End': next = tabs.length - 1; break;
      case 'ArrowLeft': next = (index + tabs.length - 1) % tabs.length; break;
      case 'ArrowRight': next = (index + 1) % tabs.length; break;
      default: return;
    }
    event.preventDefault();
    showView(next, true);
  });
});

document.querySelectorAll('dialog').forEach(dialog => {
  dialog.querySelector('.dismiss').addEventListener('click', () => dialog.close());
  dialog.addEventListener('click', event => {
    if (event.target !== dialog) return;
    const {left, top, right, bottom} = dialog.getBoundingClientRect();
    if (event.clientX < left || event.clientX > right || event.clientY < top || event.clientY > bottom) dialog.close();
  });
});

function setScale(actual) {
  pan.classList.toggle('actual', actual);
  byId('scale').setAttribute('aria-pressed', String(actual));
  pan.scrollLeft = (pan.scrollWidth - pan.clientWidth) / 2;
  pan.scrollTop = (pan.scrollHeight - pan.clientHeight) / 2;
}

function enlarge() {
  byId('light-title').textContent = tabs[current].textContent;
  const image = pan.querySelector('img');
  image.src = preview.src;
  image.alt = translate(...views[current].alt);
  byId('lightbox').showModal();
  setScale(false);
}

byId('preview').addEventListener('click', enlarge);
byId('expand-view').addEventListener('click', enlarge);
byId('scale').addEventListener('click', () => setScale(!pan.classList.contains('actual')));
byId('run').setAttribute('aria-haspopup', 'dialog');
byId('run').addEventListener('click', event => {
  event.preventDefault();
  byId('status').textContent = '';
  byId('install').showModal();
});
byId('copy-command').addEventListener('click', async () => {
  const code = byId('commands');
  let success = false;
  try {
    await navigator.clipboard.writeText(code.textContent);
    success = true;
  } catch {
    const range = document.createRange();
    range.selectNodeContents(code);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    try { success = document.execCommand('copy'); } catch {}
    if (success) selection.removeAllRanges();
  }
  byId('status').textContent = success
    ? translate('已复制 5 行命令，粘贴到终端运行。', 'Copied all five lines. Paste into your terminal to run.')
    : translate('已选中命令，请手动复制。', 'Commands selected. Copy the selection manually.');
});

byId('watch').addEventListener('click', () => {
  byId('film').showModal();
  video.src = 'FrameTrace-heat-exchanger.mp4';
  video.play().catch(() => { /* Native controls remain available. */ });
});
byId('film').addEventListener('close', () => {
  video.pause();
  video.removeAttribute('src');
  video.load();
});
translatePage();
