// Inbox and LINE settings views
export function lineViews({request, startView, element, button, notify, showTicket}) {
  async function inbox(linked = false) {
    const root = startView('ข้อความเข้า', linked ? 'ข้อความที่อยู่ในเคสแล้ว' : 'ข้อความที่ยังไม่อยู่ในเคส').parentElement;
    root.append(button(linked ? 'ดูข้อความใหม่' : 'ดูข้อความในเคส', () => inbox(!linked)));
    for (const m of await request(`/channels/inbox?linked=${linked}`)) {
      const card = element('section', null, 'card');
      card.append(element('p', m.text), element('small', `${new Date(m.created_at).toLocaleString('th-TH')} · ${m.group_id ? 'กลุ่ม' : 'OA'} ${m.ticket_id ? `· เคส #${m.ticket_id}` : ''}`));
      const post = async (action, body) => { const r = await request(`/channels/messages/${m.id}/${action}`, {method: 'POST', body}); await showTicket(r.ticket_id); };
      if (!linked) card.append(button('แปลงเป็นเคส', () => post('convert')));
      else card.append(button('เปิดเคส', () => showTicket(m.ticket_id)), button('แยกเป็นเคสใหม่', () => post('move', {ticket_id: null})),
        button('ย้าย', () => { const id = Number(window.prompt('ย้ายไปเคส # (เลข id)')); if (id) return post('move', {ticket_id: id}); }));
      root.append(card);
    }
  }
  async function settings() {
    const root = startView('LINE', 'เชื่อมบัญชีและตั้งค่าแจ้งเตือน').parentElement;
    const code = element('p');
    root.append(button('เชื่อม LINE', async () => { const r = await request('/me/line-link-code', {method: 'POST'}); code.textContent = `ส่งรหัส ${r.code} เข้า LINE OA ภายใน 10 นาที`; }, 'primary'), code);
    const prefs = await request('/me/notification-preferences');
    const names = {new_case: 'เคสใหม่', assigned: 'มอบหมาย', sla_75: 'SLA 75%', sla_breach: 'เกิน SLA', customer_reply: 'ลูกค้าตอบ', draft_summary: 'สรุปเคสร่าง'};
    const boxes = prefs.events.map(event => { const label = element('label', names[event]), box = element('input'); box.type = 'checkbox'; box.value = event; box.checked = !prefs.disabled_events.includes(event); label.prepend(box); root.append(label); return box; });
    root.append(button('บันทึก', async () => { await request('/me/notification-preferences', {method: 'PUT', body: {disabled_events: boxes.filter(b => !b.checked).map(b => b.value)}}); notify('บันทึกแล้ว'); }, 'primary'));
    const groups = await request('/line-groups').catch(() => null);  // Admin only
    if (groups) {
      root.append(element('h2', 'กลุ่ม LINE'));
      for (const g of groups) root.append(element('p', `${g.group_id} → ${g.organization_id ?? 'ยังไม่ผูก'}`),
        button('ผูกองค์กร', async () => { const id = Number(window.prompt('รหัสองค์กร')); if (id) { await request(`/line-groups/${encodeURIComponent(g.group_id)}`, {method: 'PUT', body: {organization_id: id}}); await settings(); } }));
    }
  }
  return {inbox, settings};
}
