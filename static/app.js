(() => {
  'use strict';

  const state = {
    result: null,
    cases: [],
    health: null,
    loading: false,
    confirmed: false
  };

  function byId(id) {
    return document.getElementById(id);
  }

  function isNetworkError(err) {
    return err instanceof TypeError;
  }

  function setStatus(message, kind) {
    const el = byId('status');
    if (!el) return;
    el.textContent = message || '';
    el.className = 'status-line' + (kind ? ' status-' + kind : '');
  }

  function setMode(mode, model) {
    const el = byId('mode');
    if (!el) return;
    if (mode === 'mock') {
      el.textContent = '规则演示·未调用模型';
      el.className = 'mode-badge mode-mock';
    } else if (mode === 'live') {
      el.textContent = model ? '真实模型·' + model : '真实模型';
      el.className = 'mode-badge mode-live';
    } else {
      el.textContent = '后端未连接';
      el.className = 'mode-badge mode-off';
    }
  }

  async function api(path, options) {
    const response = await fetch(path, options);
    let data = null;
    try {
      data = await response.json();
    } catch (err) {
      data = null;
    }
    if (!response.ok) {
      const message = data && data.error
        ? data.error
        : '请求失败（HTTP ' + response.status + '）';
      throw new Error(message);
    }
    return data;
  }

  async function loadHealth() {
    try {
      const data = await api('/api/health');
      state.health = data || {};
      setMode(state.health.mode, state.health.model);
    } catch (err) {
      setMode(null, '');
      if (isNetworkError(err)) {
        setStatus('无法连接后端，请确认服务已启动。', 'error');
      } else {
        setStatus(err.message, 'error');
      }
    }
  }

  async function loadCases() {
    const select = byId('sample');
    try {
      const data = await api('/api/cases');
      state.cases = Array.isArray(data) ? data : [];
      select.replaceChildren();
      const placeholder = document.createElement('option');
      placeholder.value = '';
      placeholder.textContent = '请选择练习案例';
      select.appendChild(placeholder);
      state.cases.forEach((item) => {
        const option = document.createElement('option');
        option.value = item.id;
        option.textContent = item.label || item.id;
        select.appendChild(option);
      });
      select.disabled = state.cases.length === 0;
    } catch (err) {
      select.disabled = true;
      if (isNetworkError(err)) {
        setStatus('无法连接后端，请确认服务已启动。', 'error');
      } else {
        setStatus(err.message, 'error');
      }
    }
  }

  function fillForm(request) {
    if (!request) return;
    byId('name').value = request.name || '';
    byId('purpose').value = request.purpose || '';
    byId('participants').value = request.participants == null ? '' : request.participants;
    byId('duration').value = request.duration_minutes == null ? '' : request.duration_minutes;
    byId('budget').value = request.budget_cents == null
      ? ''
      : (Number(request.budget_cents) / 100).toFixed(2);
    byId('organizers').value = Array.isArray(request.organizers)
      ? request.organizers.join('、')
      : '';
  }

  function onSampleChange() {
    const id = byId('sample').value;
    const found = state.cases.find((item) => item.id === id);
    if (!found) return;
    fillForm(found.request || {});
    setStatus('已填入练习案例，可继续修改后生成。', 'info');
  }

  function readForm() {
    const name = byId('name').value.trim();
    const purpose = byId('purpose').value;
    const participants = Number(byId('participants').value);
    const duration = Number(byId('duration').value);
    const budgetRaw = byId('budget').value.trim();
    const organizers = byId('organizers').value
      .split(/[,，、;；]/)
      .map((item) => item.trim())
      .filter(Boolean);

    if (name.length < 1 || name.length > 40) {
      throw new Error('活动名称需为 1 到 40 个字。');
    }
    if (purpose.length > 500) {
      throw new Error('活动目标不能超过 500 个字。');
    }
    if (!Number.isInteger(participants) || participants < 1 || participants > 1000) {
      throw new Error('参与人数需为 1 到 1000 的整数。');
    }
    if (!Number.isInteger(duration) || duration < 60 || duration > 240) {
      throw new Error('活动时长需为 60 到 240 分钟的整数。');
    }
    if (budgetRaw === '') {
      throw new Error('请填写预算金额（元）。');
    }
    const budgetYuan = Number(budgetRaw);
    if (!Number.isFinite(budgetYuan) || budgetYuan < 0) {
      throw new Error('预算需为不小于 0 的数字。');
    }
    const budgetCents = Math.round(budgetYuan * 100);
    if (budgetCents > 1000000) {
      throw new Error('预算不能超过 10000 元。');
    }
    if (organizers.length < 1 || organizers.length > 10) {
      throw new Error('筹备人员需为 1 到 10 位。');
    }
    const seen = new Set();
    for (const person of organizers) {
      if (person.length < 1 || person.length > 12) {
        throw new Error('每位筹备人员姓名需为 1 到 12 个字。');
      }
      if (seen.has(person)) {
        throw new Error('筹备人员姓名不能重复。');
      }
      seen.add(person);
    }

    return {
      name: name,
      purpose: purpose,
      participants: participants,
      duration_minutes: duration,
      budget_cents: budgetCents,
      organizers: organizers
    };
  }

  async function generatePlan() {
    if (state.loading) return;

    let request;
    try {
      request = readForm();
    } catch (err) {
      setStatus(err.message, 'error');
      return;
    }

    state.loading = true;
    const button = byId('generate');
    button.disabled = true;
    button.textContent = '生成中…';
    byId('confirm').disabled = true;
    byId('download').disabled = true;
    setStatus('正在生成筹备方案，请稍候…', 'info');

    try {
      const result = await api('/api/plan', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(request)
      });
      state.result = result;
      state.confirmed = false;
      renderResult(result);
      if (result.mode === 'mock') {
        setStatus('已生成规则演示方案（未调用真实模型）。', 'success');
      } else if (result.mode === 'live') {
        setStatus('已生成真实模型方案。', 'success');
      } else {
        setStatus('方案已生成。', 'success');
      }
    } catch (err) {
      resetResult();
      if (isNetworkError(err)) {
        setStatus('无法连接后端，请确认服务已启动后重试。', 'error');
      } else {
        setStatus(err.message, 'error');
      }
    } finally {
      state.loading = false;
      button.disabled = false;
      button.textContent = '生成筹备方案';
    }
  }

  function resetResult() {
    state.result = null;
    state.confirmed = false;
    const root = byId('result');
    root.replaceChildren();
    const empty = el('div', 'empty-state');
    empty.appendChild(el('h4', '', '生成未成功'));
    empty.appendChild(el('p', '', '已清除上一次的待确认方案，请检查表单后重新生成。'));
    root.appendChild(empty);
    const verdictEl = byId('verdict');
    verdictEl.textContent = '';
    verdictEl.hidden = true;
    verdictEl.className = 'verdict-badge';
    byId('actions').hidden = true;
    byId('confirm').disabled = true;
    byId('download').disabled = true;
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function money(cents) {
    const value = Number(cents);
    const safe = Number.isFinite(value) ? value : 0;
    const sign = safe < 0 ? '-' : '';
    return sign + '¥' + (Math.abs(safe) / 100).toFixed(2);
  }

  function verdictClass(verdict) {
    if (verdict === '通过') return 'verdict-pass';
    if (verdict === '需修改') return 'verdict-warn';
    if (verdict === '需补充') return 'verdict-info';
    return '';
  }

  function statCard(label, value, extraClass) {
    const card = el('div', 'stat-card');
    card.appendChild(el('div', 'stat-label', label));
    card.appendChild(el('div', 'stat-value' + (extraClass ? ' ' + extraClass : ''), value));
    return card;
  }

  function buildList(items) {
    const list = el('ul', 'list');
    items.forEach((item) => list.appendChild(el('li', '', item)));
    return list;
  }

  function buildTable(headers, rows) {
    const wrap = el('div', 'table-wrap');
    const table = document.createElement('table');
    const thead = document.createElement('thead');
    const headRow = document.createElement('tr');
    headers.forEach((header) => headRow.appendChild(el('th', '', header)));
    thead.appendChild(headRow);
    table.appendChild(thead);
    const tbody = document.createElement('tbody');
    rows.forEach((cells) => {
      const row = document.createElement('tr');
      cells.forEach((cell) => row.appendChild(el('td', '', cell)));
      tbody.appendChild(row);
    });
    table.appendChild(tbody);
    wrap.appendChild(table);
    return wrap;
  }

  function renderResult(result) {
    const root = byId('result');
    root.replaceChildren();

    const analysis = result.analysis || {};
    const plan = result.plan || {};
    const checks = result.checks || {};
    const review = result.review || {};
    const request = result.request || {};

    const summary = el('section', 'result-block');
    summary.appendChild(el('h4', 'block-title', '活动摘要'));
    const summaryHead = el('p', 'summary-head');
    summaryHead.appendChild(el('strong', '', request.name || '活动'));
    if (analysis.activity_type) {
      summaryHead.appendChild(el('span', 'chip', analysis.activity_type));
    }
    summary.appendChild(summaryHead);
    if (analysis.summary) {
      summary.appendChild(el('p', 'summary-text', analysis.summary));
    }
    root.appendChild(summary);

    const stats = el('section', 'result-block');
    const statGrid = el('div', 'stat-grid');
    statGrid.appendChild(statCard('预计支出', money(checks.total_cost_cents), ''));
    statGrid.appendChild(statCard(
      '预算余额',
      money(checks.remaining_cents),
      Number(checks.remaining_cents) < 0 ? 'negative' : ''
    ));
    statGrid.appendChild(statCard(
      '流程总时长',
      (Number(checks.agenda_minutes) || 0) + ' 分钟',
      ''
    ));
    stats.appendChild(statGrid);
    root.appendChild(stats);

    const notesBlock = el('section', 'result-block');
    notesBlock.appendChild(el('h4', 'block-title', '教学草案说明'));
    if (result.notice) {
      notesBlock.appendChild(el('p', 'summary-text', result.notice));
    }
    if (Array.isArray(plan.notes) && plan.notes.length) {
      notesBlock.appendChild(buildList(plan.notes));
    }
    root.appendChild(notesBlock);

    const missing = Array.isArray(result.missing_info) ? result.missing_info : [];
    if (missing.length) {
      const missingBlock = el('section', 'result-block');
      missingBlock.appendChild(el('h4', 'block-title', '待补充信息'));
      missingBlock.appendChild(buildList(missing));
      root.appendChild(missingBlock);
    }

    const venueBlock = el('section', 'result-block');
    venueBlock.appendChild(el('h4', 'block-title', '场地安排'));
    if (checks.venue) {
      venueBlock.appendChild(el(
        'p',
        'summary-text',
        (checks.venue.name || checks.venue.id) + '（' + checks.venue.id + '）'
      ));
      venueBlock.appendChild(el(
        'p',
        'meta-text',
        '容量 ' + checks.venue.capacity + ' 人 · 费用 ' + money(checks.venue.fee_cents)
      ));
    } else {
      venueBlock.appendChild(el('p', 'summary-text', '未安排场地：没有满足容量要求且预算允许的场地。'));
    }
    root.appendChild(venueBlock);

    const agenda = Array.isArray(plan.agenda) ? plan.agenda : [];
    const agendaBlock = el('section', 'result-block');
    agendaBlock.appendChild(el('h4', 'block-title', '活动流程'));
    agendaBlock.appendChild(buildTable(
      ['环节', '时长'],
      agenda.map((item) => [item.title || '', (Number(item.minutes) || 0) + ' 分钟'])
    ));
    root.appendChild(agendaBlock);

    const bill = Array.isArray(checks.material_bill) ? checks.material_bill : [];
    const budgetRows = bill.map((item) => [
      item.name || '',
      (Number(item.quantity) || 0) + (item.unit ? ' ' + item.unit : ''),
      money(item.unit_price_cents),
      money(item.subtotal_cents)
    ]);
    if (checks.venue) {
      budgetRows.push([
        '场地费用',
        '1 场',
        money(checks.venue.fee_cents),
        money(checks.venue.fee_cents)
      ]);
    }
    budgetRows.push(['合计', '', '', money(checks.total_cost_cents)]);
    const budgetBlock = el('section', 'result-block');
    budgetBlock.appendChild(el('h4', 'block-title', '预算明细'));
    budgetBlock.appendChild(buildTable(['项目', '数量', '单价', '小计'], budgetRows));
    root.appendChild(budgetBlock);

    const tasks = Array.isArray(plan.tasks) ? plan.tasks : [];
    const taskBlock = el('section', 'result-block');
    taskBlock.appendChild(el('h4', 'block-title', '筹备分工'));
    taskBlock.appendChild(buildTable(
      ['任务', '负责人', '交付物'],
      tasks.map((item) => [item.title || '', item.owner || '', item.deliverable || ''])
    ));
    root.appendChild(taskBlock);

    const reviewBlock = el('section', 'result-block');
    reviewBlock.appendChild(el('h4', 'block-title', '审核与调整建议'));
    if (Array.isArray(review.notes) && review.notes.length) {
      reviewBlock.appendChild(buildList(review.notes));
    }
    const issues = Array.isArray(checks.issues) ? checks.issues : [];
    if (issues.length) {
      reviewBlock.appendChild(el('p', 'meta-text', '程序检查发现：'));
      reviewBlock.appendChild(buildList(issues));
    }
    root.appendChild(reviewBlock);

    const trace = Array.isArray(result.trace) ? result.trace : [];
    const traceBlock = el('details', 'trace-block');
    traceBlock.appendChild(el('summary', 'trace-summary', '三个 Agent 结构化执行记录'));
    const traceList = el('div', 'trace-list');
    trace.forEach((step) => {
      const item = el('details', 'trace-item');
      item.appendChild(el(
        'summary',
        'trace-name',
        (step.agent || 'agent') + ' · ' + (Number(step.elapsed_ms) || 0) + ' ms'
      ));
      const pre = el('pre', 'trace-pre');
      pre.textContent = JSON.stringify(step.output, null, 2);
      item.appendChild(pre);
      traceList.appendChild(item);
    });
    if (!trace.length) {
      traceList.appendChild(el('p', 'empty-note', '本次响应未包含执行记录。'));
    }
    traceBlock.appendChild(traceList);
    root.appendChild(traceBlock);

    const verdictEl = byId('verdict');
    verdictEl.textContent = result.verdict || '未判定';
    verdictEl.className = 'verdict-badge ' + verdictClass(result.verdict);
    verdictEl.hidden = false;

    byId('actions').hidden = false;
    byId('confirm').disabled = !result.can_confirm || state.confirmed;
    byId('download').disabled = false;
  }

  async function confirmPlan() {
    if (!state.result || !state.result.can_confirm || state.confirmed) return;
    const button = byId('confirm');
    button.disabled = true;
    try {
      await api('/api/confirm', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ result_id: state.result.result_id })
      });
      state.confirmed = true;
      setStatus('方案已确认，任务已写入任务板。', 'success');
      await loadBoard();
    } catch (err) {
      if (isNetworkError(err)) {
        setStatus('无法连接后端，请确认服务已启动。', 'error');
      } else {
        setStatus(err.message, 'error');
      }
      button.disabled = false;
    }
  }

  function downloadResult() {
    if (!state.result) return;
    const blob = new Blob([JSON.stringify(state.result, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = 'event-plan.json';
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  }

  async function loadBoard() {
    const root = byId('board');
    try {
      const data = await api('/api/board');
      const records = Array.isArray(data) ? data : [];
      root.replaceChildren();
      if (!records.length) {
        root.appendChild(el(
          'p',
          'empty-note',
          '暂无已确认的活动。生成并通过审核的方案确认后会显示在这里。'
        ));
        return;
      }
      records.forEach((record) => root.appendChild(renderBoardRecord(record)));
    } catch (err) {
      root.replaceChildren();
      if (isNetworkError(err)) {
        root.appendChild(el('p', 'empty-note', '无法连接后端，请确认服务已启动。'));
      } else {
        root.appendChild(el('p', 'empty-note', err.message));
      }
    }
  }

  function renderBoardRecord(record) {
    const wrap = el('article', 'board-record');
    const head = el('div', 'board-record-head');
    head.appendChild(el('h4', 'board-name', record.name || '未命名活动'));
    head.appendChild(el(
      'span',
      'board-mode',
      record.mode === 'live' ? '真实模型任务' : '规则演示任务'
    ));
    wrap.appendChild(head);

    const grid = el('div', 'task-grid');
    const tasks = Array.isArray(record.tasks) ? record.tasks : [];
    tasks.forEach((task) => {
      const card = el('div', 'task-card');
      card.appendChild(el('h5', 'task-title', task.title || '未命名任务'));
      card.appendChild(el('p', 'task-meta', '负责人：' + (task.owner || '—')));
      card.appendChild(el('p', 'task-meta', '交付物：' + (task.deliverable || '—')));
      const select = document.createElement('select');
      select.className = 'task-status';
      ['待开始', '进行中', '已完成'].forEach((status) => {
        const option = document.createElement('option');
        option.value = status;
        option.textContent = status;
        if (task.status === status) option.selected = true;
        select.appendChild(option);
      });
      select.addEventListener('change', () => {
        updateTask(task.id, select.value, select);
      });
      card.appendChild(select);
      grid.appendChild(card);
    });
    wrap.appendChild(grid);
    return wrap;
  }

  async function updateTask(taskId, status, select) {
    select.disabled = true;
    try {
      await api('/api/task', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ task_id: taskId, status: status })
      });
      setStatus('任务状态已更新。', 'success');
      select.disabled = false;
    } catch (err) {
      if (isNetworkError(err)) {
        setStatus('无法连接后端，请确认服务已启动。', 'error');
      } else {
        setStatus(err.message, 'error');
      }
      await loadBoard();
    }
  }

  function init() {
    byId('generate').addEventListener('click', generatePlan);
    byId('confirm').addEventListener('click', confirmPlan);
    byId('download').addEventListener('click', downloadResult);
    byId('refresh-board').addEventListener('click', loadBoard);
    byId('sample').addEventListener('change', onSampleChange);
    loadHealth();
    loadCases();
    loadBoard();
  }

  document.addEventListener('DOMContentLoaded', init);
})();