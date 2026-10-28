'use strict';
const $ = (id) => document.getElementById(id);
const ui = { human:$('human'), time:$('time'), newGame:$('new-game'), save:$('save'), load:$('load'), file:$('position-file'), retry:$('retry') };
let position = null, busy = false, epoch = 0, history = [], lastMove = -1, lastAnalysis = null, failure = null, toastTimer;
const humanSide = () => Number(ui.human.value);
const state = () => position.state;
const terminal = () => position && position.terminal !== null && position.terminal !== undefined && position.terminal !== false;
function toast(message) { $('toast').textContent = message; $('toast').hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => { $('toast').hidden = true; }, 6500); }
async function api(path, payload) {
  const response = await fetch('/api/' + path, { method:payload ? 'POST' : 'GET', headers:payload ? {'Content-Type':'application/json'} : {}, body:payload ? JSON.stringify(payload) : undefined });
  let data; try { data = await response.json(); } catch (_) { throw new Error('Сервер вернул некорректный ответ. Проверьте окно запуска.'); }
  if (!response.ok || data.error) throw new Error(data.error || `Ошибка сервера (${response.status})`);
  return data;
}
function setBusy(value) { busy = value; render(); }
function ownerOf(pit) { const side = Math.floor(pit / 9), local = pit % 9; return state().tuzes[1 - side] === local ? 1 - side : -1; }
function makePit(pit) {
  const count = state().pits[pit], owner = ownerOf(pit), legal = !busy && !failure && !terminal() && state().side === humanSide() && position.legal.includes(pit);
  const button = document.createElement('button'); button.className = 'pit' + (legal ? ' legal' : '') + (owner >= 0 ? ' tuz' : '') + (count === 0 ? ' empty' : '') + (lastMove === pit ? ' last' : '');
  button.disabled = !legal;
  const label = owner >= 0 ? `Туз ${owner === humanSide() ? 'ваш' : 'движка'}` : `${count} камней`;
  button.setAttribute('aria-label', `Лунка ${pit % 9 + 1}, ${label}${legal ? ', сделать ход' : ''}`);
  button.title = owner >= 0 ? label : `Лунка ${pit % 9 + 1}: ${count}`;
  const bowl = document.createElement('span'); bowl.className = 'pit-bowl';
  const numeral = document.createElement('span'); numeral.className = 'pit-count'; numeral.textContent = owner >= 0 ? 'ТУЗ' : count;
  const stones = document.createElement('span'); stones.className = 'stones'; stones.setAttribute('aria-hidden','true');
  if (owner >= 0) stones.textContent = owner === humanSide() ? 'ВАШ' : 'ДВИЖКА';
  else for (let i = 0; i < Math.min(count, 5); i++) { const dot = document.createElement('i'); dot.className = 'stone'; stones.append(dot); }
  const number = document.createElement('span'); number.className = 'pit-number'; number.textContent = pit % 9 + 1;
  bowl.append(numeral,stones); button.append(bowl,number); button.addEventListener('click',() => play(pit)); return button;
}
function render() {
  for (const control of [ui.human,ui.time,ui.newGame,ui.load,ui.file]) control.disabled = busy;
  ui.save.disabled = busy || !position; ui.retry.hidden = !failure; ui.retry.disabled = busy;
  $('human-side').textContent = humanSide() === 0 ? 'Первый игрок' : 'Второй игрок'; $('engine-side').textContent = humanSide() === 0 ? 'Второй игрок' : 'Первый игрок';
  $('history-empty').hidden = history.length > 0;
  $('history-empty').textContent = position && state().side !== humanSide() ? 'Движок откроет партию. История появится после первого хода.' : 'Первые камни ещё на месте. Партия начинается с вашего хода.';
  if (!position) return;
  const opponent = 1 - humanSide();
  const scores = position.display_scores || state().scores;
  $('human-score').textContent = scores[humanSide()]; $('engine-score').textContent = scores[opponent];
  $('human-row').replaceChildren(...Array.from({length:9},(_,i) => makePit(humanSide()*9+i)));
  $('opponent-row').replaceChildren(...Array.from({length:9},(_,i) => makePit(opponent*9+8-i)));
  const status = $('status'); status.className = 'status';
  if (failure) { status.classList.add('error'); $('status-title').textContent = 'Не удалось завершить действие'; $('status-detail').textContent = 'Позиция сохранена. Можно повторить ход движка или начать новую партию.'; }
  else if (terminal()) {
    status.classList.add('finished');
    $('status-title').textContent = scores[humanSide()] === scores[opponent] ? 'Ничья · 81 : 81' : scores[humanSide()] > scores[opponent] ? 'Вы победили!' : 'Победил нейродвижок';
    $('status-detail').textContent = `Партия завершена. Ваш казан: ${scores[humanSide()]}, казан движка: ${scores[opponent]}.`;
  } else if (busy) { status.classList.add('busy'); $('status-title').textContent = state().side !== humanSide() ? 'Движок думает…' : 'Проверяем ход…'; $('status-detail').textContent = state().side !== humanSide() ? `Нейросетевой поиск · до ${Number(ui.time.value)/1000} с на ход` : 'Обновляем положение камней'; }
  else { $('status-title').textContent = 'Ваш ход'; $('status-detail').textContent = 'Выберите зелёную лунку на нижнем ряду.'; }
  $('depth').textContent = lastAnalysis ? lastAnalysis.depth : '—';
  $('elapsed').textContent = lastAnalysis ? (Number(lastAnalysis.time_ms ?? lastAnalysis.ms ?? 0)/1000).toFixed(2).replace('.',',') : '—';
  $('analysis-caption').textContent = busy && state().side !== humanSide() ? 'Ищем лучший ход в отведённое время…' : lastAnalysis ? `Последний ход движка — лунка ${Number(lastAnalysis.global_move ?? lastAnalysis.move) % 9 + 1}.` : 'Движок подключит нейросеть, когда наступит его ход.';
  $('move-count').textContent = history.length;
  $('history').replaceChildren(...history.map((entry,i) => { const li = document.createElement('li'); const index = document.createElement('span'); index.className='move-index';index.textContent=i+1;const who=document.createElement('span');who.textContent=entry.side===humanSide()?'Вы':'Движок';const pit=document.createElement('span');pit.className='move-pit';pit.textContent=`Лунка ${entry.move%9+1}`;li.append(index,who,pit);return li;}));
}
async function play(move) {
  if (busy || failure || !position || terminal() || state().side !== humanSide() || !position.legal.includes(move)) return;
  const token = ++epoch, before = state(); failure = null; setBusy(true);
  try { const result = await api('move',{state:before,move}); if (token !== epoch) return; position=result;lastMove=move;history.push({side:before.side,move});render(); await engineTurn(token); }
  catch (error) { if(token===epoch){failure=error.message;toast(error.message);} }
  finally { if(token===epoch)setBusy(false); }
}
async function engineTurn(token) {
  if (!position || terminal() || state().side === humanSide()) return;
  const before=state();render();
  const result=await api('analyze',{state:before,time_ms:Number(ui.time.value)});
  if(token!==epoch)return;
  const analysis=result.analysis;
  let move=Number(analysis.global_move ?? analysis.move);
  if (!position.legal.includes(move) && position.legal.includes(before.side*9+move-1)) move=before.side*9+move-1;
  if (!position.legal.includes(move)) throw new Error('Движок не вернул допустимый ход. Позиция сохранена.');
  let next=result.position;
  // The API returns the analyzed position; applying a move remains an explicit rule operation.
  if (!next || next.state.side===before.side) next=await api('move',{state:before,move});
  if(token!==epoch)return;
  position=next;lastMove=move;lastAnalysis={...analysis,global_move:move};history.push({side:before.side,move});render();
}
async function newGame() {
  if(busy)return;const token=++epoch;failure=null;setBusy(true);
  try { const result=await api('new');if(token!==epoch)return;position=result;history=[];lastMove=-1;lastAnalysis=null;render();await engineTurn(token); }
  catch(error){if(token===epoch){failure=error.message;toast(error.message);if(!position){$('status-title').textContent='Нет связи с локальным сервером';$('status-detail').textContent='Проверьте окно запуска и нажмите «Новая партия».';}}}
  finally {if(token===epoch)setBusy(false);}
}
ui.newGame.addEventListener('click',newGame);
ui.human.addEventListener('change',newGame);
ui.retry.addEventListener('click',async()=>{if(busy)return;if(!position||state().side===humanSide()){failure=null;render();return;}const token=++epoch;failure=null;setBusy(true);try{await engineTurn(token);}catch(error){if(token===epoch){failure=error.message;toast(error.message);}}finally{if(token===epoch)setBusy(false);}});
ui.save.addEventListener('click',()=>{if(busy||!position)return;const blob=new Blob([JSON.stringify(state(),null,2)],{type:'application/json'});const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download='toguz-position.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);});
ui.load.addEventListener('click',()=>{if(!busy)ui.file.click();});
ui.file.addEventListener('change',async()=>{
  const file=ui.file.files[0];if(!file||busy)return;
  const token=++epoch;let loaded=false;setBusy(true);
  try{if(file.size>1000000)throw new Error('Файл позиции слишком большой. Выберите JSON до 1 МБ.');const content=JSON.parse((await file.text()).replace(/^\uFEFF/,''));const result=await api('validate',{state:content.state||content});if(token!==epoch)return;position=result;loaded=true;history=[];lastMove=-1;lastAnalysis=null;failure=null;render();await engineTurn(token);}
  catch(error){if(token===epoch){if(loaded)failure=error.message;toast(`${loaded?'Ошибка хода движка':'Не удалось загрузить позицию'}: ${error.message}`);}}
  finally{ui.file.value='';if(token===epoch)setBusy(false);}
});
newGame();
