const $ = s => document.querySelector(s), KEY = 'isms_quick_token';
let token = localStorage.getItem(KEY);
const show = () => { $('#login').hidden = !!token; $('#capture').hidden = !token; };
$('#login').onsubmit = async e => {
  e.preventDefault();
  const r = await fetch('/api/v1/auth/login', {method: 'POST', body: new URLSearchParams(new FormData(e.target))});
  if (!r.ok) { $('#out').textContent = 'เข้าสู่ระบบไม่สำเร็จ'; return; }
  token = (await r.json()).access_token; localStorage.setItem(KEY, token); $('#out').textContent = ''; show();
};
$('#capture').onsubmit = async e => {
  e.preventDefault();
  const r = await fetch('/api/v1/channels/quick-capture', {method: 'POST', headers: {'Content-Type': 'application/json', Authorization: `Bearer ${token}`}, body: JSON.stringify({text: e.target.text.value})});
  if (r.status === 401) { token = null; localStorage.removeItem(KEY); show(); return; }  // text stays in the box
  $('#out').textContent = r.ok ? `บันทึกเคสร่าง #${(await r.json()).ticket_id} แล้ว` : 'บันทึกไม่สำเร็จ';
  if (r.ok) e.target.reset();
};
show();
