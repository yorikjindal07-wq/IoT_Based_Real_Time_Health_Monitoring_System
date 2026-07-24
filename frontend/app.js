const $ = id => document.getElementById(id);
const api = '/api/v1';
let active = '';
const titles = {live:'Good to see you.', insights:'AI health guardian', history:'Health history', alerts:'Alerts centre', patient:'Patient intake', prediction:'Prediction dashboard', doctor:'Care team'};

function showView(name) {
  document.querySelectorAll('.view').forEach(view => view.hidden = view.id !== name);
  document.querySelectorAll('[data-view]').forEach(button => button.classList.toggle('active', button.dataset.view === name));
  $('pageTitle').textContent = titles[name];
  window.scrollTo({top:0, behavior:'smooth'});
  if (name === 'insights') loadInsights();
  if (name === 'history') loadHistory();
  if (name === 'prediction') loadPredictionSensorContext();
}
document.querySelectorAll('[data-view]').forEach(button => button.addEventListener('click', event => { event.preventDefault(); showView(button.dataset.view); }));
async function json(url, options) {
  const response = await fetch(api + url, options);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const detail = Array.isArray(body.detail)
      ? body.detail.map(issue => `${issue.loc.at(-1)}: ${issue.msg}`).join('; ')
      : body.detail;
    throw new Error(detail || 'Request failed');
  }
  return response.json();
}
function initials(name) { return name.split(' ').map(part => part[0]).slice(0,2).join('').toUpperCase(); }

const liveMetrics = [
  {key:'heart_rate', value:'hr', chart:'hrChart', gauge:'hrGauge', decimals:0, max:200},
  {key:'spo2', value:'spo2', chart:'spo2Chart', gauge:'spo2Gauge', decimals:1, max:100},
  {key:'temperature_f', value:'temp', chart:'tempChart', decimals:1},
  {key:'ecg', value:'ecg', chart:'ecgChart', decimals:0}
];
function clearLiveReadings(message = 'Waiting for sensor data') { liveMetrics.forEach(metric => { $(metric.value).textContent = '--'; $(metric.chart).innerHTML = `<span>${message}</span>`; if (metric.gauge) $(metric.gauge).style.setProperty('--gauge-value', 0); }); }
function drawChart(chartId, values, label) {
  const chart = $(chartId); const points = values.filter(value => Number.isFinite(value));
  if (!points.length) { chart.innerHTML = '<span>No sensor readings received</span>'; return; }
  const width = 240, height = 82, pad = 6; let low = Math.min(...points), high = Math.max(...points);
  if (low === high) { low -= 1; high += 1; } const range = high - low;
  const path = points.map((value, index) => `${index ? 'L' : 'M'} ${(index / Math.max(points.length - 1, 1) * (width - pad * 2) + pad).toFixed(1)} ${(height - pad - ((value - low) / range) * (height - pad * 2)).toFixed(1)}`).join(' ');
  const lastX = (width - pad).toFixed(1), lastY = (height - pad - ((points.at(-1) - low) / range) * (height - pad * 2)).toFixed(1);
  chart.innerHTML = `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="${label} history graph, latest value ${points.at(-1)}"><title>${label} history</title><path class="chart-grid" d="M${pad} 20H${width-pad} M${pad} 42H${width-pad} M${pad} 64H${width-pad}"/><path class="chart-area" d="${path} L${lastX} ${height-pad} L${pad} ${height-pad}Z"/><path class="chart-line" d="${path}"/><circle class="chart-dot" cx="${lastX}" cy="${lastY}" r="3.5"/></svg>`;
}
function updateLiveCharts(history) { liveMetrics.forEach(metric => drawChart(metric.chart, history.filter(row => typeof row[metric.key] === 'number' && Number.isFinite(row[metric.key])).map(row => row[metric.key]), metric.key.replace('_', ' '))); }
async function devices() { try { const ds = await json('/devices'); const newestFirst = [...ds].sort((a, b) => new Date(b.timestamp) - new Date(a.timestamp)); $('device').innerHTML = newestFirst.length ? newestFirst.map(x => `<option>${x.device_id}</option>`).join('') : '<option>No wearable connected</option>'; if (newestFirst.length) { active = $('device').value; showLive(); } else { $('deviceStatus').textContent = 'No wearable is connected yet'; clearLiveReadings('No device connected'); } } catch (error) { $('deviceStatus').textContent = 'Unable to check device connection'; clearLiveReadings(); } }
async function showLive() { if (!active) return; try { active = $('device').value; const [status, history] = await Promise.all([json(`/devices/${active}/status`), json(`/devices/${active}/history?limit=40`)]); $('deviceStatus').textContent = status.message; if (status.status !== 'online') { clearLiveReadings('No recent sensor reading'); return; } const latest = history.at(-1); liveMetrics.forEach(metric => { const value = latest?.[metric.key]; const available = Number.isFinite(value); $(metric.value).textContent = available ? `${Number(value).toFixed(metric.decimals)}${metric.key === 'temperature_f' ? ' °F' : ''}` : '--'; if (metric.gauge) $(metric.gauge).style.setProperty('--gauge-value', available ? Math.max(0, Math.min(100, Number(value) / metric.max * 100)) : 0); }); updateLiveCharts(history); } catch (error) { $('deviceStatus').textContent = 'Waiting for a new wearable reading'; clearLiveReadings(); } }
$('device').onchange = showLive;

function prettyMetric(metric) { return metric.replaceAll('_', ' ').replace(/\b\w/g, letter => letter.toUpperCase()); }
async function loadInsights() {
  if (!active) return;
  $('insightLoading').hidden = false; $('insightContent').hidden = true;
  try {
    const [data, timeline] = await Promise.all([json(`/devices/${active}/insights`), json(`/devices/${active}/timeline`)]);
    $('insightLoading').hidden = true; $('insightContent').hidden = false;
    $('healthScore').textContent = data.health_score.score;
    $('twinReadiness').textContent = `${data.digital_twin.readiness_pct}% baseline ready · ${data.digital_twin.sample_count} readings`;
    $('summaryHeadline').textContent = data.daily_summary.headline;
    $('recommendations').innerHTML = data.daily_summary.recommendations.map(item => `<p>• ${item}</p>`).join('');
    $('emergencyLevel').textContent = data.emergency_assessment.level.toUpperCase();
    $('emergencyReason').textContent = `${data.emergency_assessment.probability}% signal score · ${data.context}`;
    $('recoveryIndex').textContent = data.recovery_index;
    $('aiDisclaimer').textContent = data.disclaimer;
    const metrics = Object.entries(data.digital_twin.metrics);
    $('baselineMetrics').innerHTML = metrics.length ? metrics.map(([key, item]) => `<div><span>${prettyMetric(key)}</span><b>${item.baseline}</b><small>personal baseline · ±${item.variation}</small></div>`).join('') : '<p class="empty">The twin needs at least 12 samples for each metric. Keep the wearable connected while it learns.</p>';
    $('explainFactors').innerHTML = data.explainability.length ? data.explainability.map(factor => `<div class="factor ${factor.strength}"><b>${factor.label}</b><span>${factor.change_pct === null ? factor.direction : `${Math.abs(factor.change_pct)}% ${factor.direction} baseline`}</span></div>`).join('') : '<p class="empty">No meaningful deviations from this device’s learned baseline.</p>';
    const forecasts = Object.entries(data.forecast);
    $('forecastList').innerHTML = forecasts.length ? forecasts.map(([key, item]) => `<div class="forecast"><span>${prettyMetric(key)}</span><b>${item.current} → ${item.next_window}</b><small>${item.direction}</small></div>`).join('') : '<p class="empty">More readings are needed before a trend outlook is shown.</p>';
    $('timeline').innerHTML = timeline.length ? timeline.map(event => `<div class="timeline-event ${event.severity}"><time>${new Date(event.timestamp).toLocaleString()}</time><b>${event.title}</b><span>${event.detail}</span></div>`).join('') : '<p class="empty">No relevant events yet.</p>';
  } catch (error) { $('insightLoading').textContent = 'AI insights need wearable history. Send a reading and try again.'; }
}

function prettyAlert(code) { return code.replaceAll('_', ' ').toLowerCase().replace(/\b\w/g, letter => letter.toUpperCase()); }
async function loadAlerts() { try { const alerts = await json('/alerts?limit=50'); $('alertList').innerHTML = alerts.length ? alerts.map(alert => `<article class="alert-card ${alert.severity} ${alert.acknowledged ? 'acknowledged' : ''}"><span class="alert-symbol">⚠</span><div><h3>${prettyAlert(alert.code)}</h3><p>${alert.message}</p><small>${new Date(alert.timestamp).toLocaleString()} · ${alert.device_id}${alert.acknowledged ? ' · Acknowledged' : ''}</small></div>${alert.acknowledged ? '' : `<button data-ack="${alert.id}">Acknowledge</button>`}</article>`).join('') : '<p class="empty">No alerts have been triggered yet.</p>'; document.querySelectorAll('[data-ack]').forEach(button => button.onclick = async () => { await json(`/alerts/${button.dataset.ack}/acknowledge`, {method:'PATCH'}); loadAlerts(); }); } catch (error) { $('alertList').innerHTML = '<p class="empty">Alerts could not be loaded.</p>'; } }
async function loadAlertSettings() { if (!active) return; try { const settings = await json(`/devices/${active}/alert-settings`); Object.entries(settings).forEach(([key, value]) => { const input = $('alertSettingsForm').elements[key]; if (input) input.value = value; }); const notifications = await json('/notifications?limit=50'); $('notificationSummary').textContent = notifications.length ? `${notifications.length} local alert message${notifications.length === 1 ? '' : 's'} queued for linked patient, family, and doctor contacts.` : 'No notification messages are queued yet. Add phone numbers in Patient intake to prepare recipients.'; } catch (error) { $('alertSettingsMessage').textContent = 'Choose an active wearable to edit thresholds.'; } }
$('alertSettingsForm').onsubmit = async event => { event.preventDefault(); if (!active) return; const message = $('alertSettingsMessage'); const values = Object.fromEntries(new FormData(event.target)); Object.keys(values).forEach(key => values[key] = Number(values[key])); try { await json(`/devices/${active}/alert-settings`, {method:'PUT', headers:{'Content-Type':'application/json'}, body:JSON.stringify(values)}); message.textContent = 'Monitoring limits saved.'; message.className = 'form-message success'; } catch (error) { message.textContent = error.message; message.className = 'form-message error'; } };
$('refreshAlerts').onclick = () => { loadAlerts(); loadAlertSettings(); };

async function patients() { try { const ps = await json('/patients'); const options = ps.length ? ps.map(p => `<option value="${p.id}">${p.full_name}</option>`).join('') : '<option value="">Add a patient first</option>'; $('screenPatient').innerHTML = options; $('patientCount').textContent = ps.length; $('doctorCount').textContent = ps.length; $('patientList').innerHTML = ps.length ? ps.map(p => `<div class="patient-item"><span class="person-badge">${initials(p.full_name)}</span><div><b>${p.full_name}</b><small>${p.device_id ? 'Wearable: ' + p.device_id : 'No wearable linked'}</small></div></div>`).join('') : '<p class="empty">Your saved profiles will appear here.</p>'; $('doctorPatients').innerHTML = ps.length ? ps.map(p => `<article class="doctor-patient"><span class="person-badge">${initials(p.full_name)}</span><h3>${p.full_name}</h3><p>${p.phone || 'No phone number provided'}</p><footer>${p.device_id ? '⌁  ' + p.device_id + ' linked' : '○  Wearable not linked'}</footer></article>`).join('') : '<p class="empty">No patient profiles yet. Add one in Patient intake.</p>'; } catch (error) { $('patientList').innerHTML = '<p class="empty">Profiles could not be loaded.</p>'; } }
$('patientForm').onsubmit = async event => {
  event.preventDefault();
  const message = $('patientMessage');
  const data = Object.fromEntries(new FormData(event.target));
  // HTML forms return empty strings for blank optional inputs. Convert those
  // to null so FastAPI receives the optional values it expects, and do not
  // accidentally save an empty wearable ID as a real, unique device ID.
  Object.keys(data).forEach(key => { data[key] = typeof data[key] === 'string' ? data[key].trim() : data[key]; if (data[key] === '') data[key] = null; });
  if (data.sex !== null) data.sex = Number(data.sex);
  message.textContent = 'Saving profile…'; message.className = 'form-message';
  try {
    await json('/patients', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)});
    event.target.reset(); message.textContent = 'Patient profile saved successfully.'; message.className = 'form-message success'; patients();
  } catch (error) { message.textContent = error.message; message.className = 'form-message error'; }
};
$('screenForm').onsubmit = async event => { event.preventDefault(); const data = Object.fromEntries(new FormData(event.target)); if (!data.patient_id) { $('predictionResult').textContent = 'Please add and select a patient profile before screening.'; return; } const task = data.task; delete data.task; Object.keys(data).forEach(key => { if (['patient_id','sex','hypertension_reported'].includes(key)) data[key] = +data[key]; else if (key !== 'survey_cycle') data[key] = +data[key]; }); $('predictionResult').textContent = 'Calculating your research estimate…'; try { const result = await json(`/patient-screening/${task}`, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)}); $('predictionResult').textContent = `${result.task}: ${(result.probability * 100).toFixed(1)}% estimated likelihood — ${result.screen_positive ? 'screen positive' : 'screen negative'}. ${result.warning}`; } catch (error) { $('predictionResult').textContent = error.message; } };
$('today').textContent = new Intl.DateTimeFormat('en-IN', {weekday:'short', day:'numeric', month:'short'}).format(new Date());
// Advanced care UI is generated here to keep the original dashboard backward compatible.
document.head.insertAdjacentHTML('beforeend', `<style>
.clinical-grid,.ecg-panel{display:none}.meter-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:22px;margin:22px 0}.meter{min-height:215px;background:#fff;border:1px solid var(--line);border-radius:18px;padding:28px;box-shadow:0 8px 25px #1c3c5312}.meter b,.meter span{display:block}.meter b{font-size:38px;margin:14px 0;color:var(--ink)}.meter-track{height:18px;border-radius:12px;background:linear-gradient(90deg,#4da878 0 30%,#e5c44d 30% 70%,#d75c59 70%);position:relative}.meter-track i{position:absolute;top:-8px;width:5px;height:34px;border-radius:4px;background:#172d43;left:var(--position,50%);box-shadow:0 1px 4px #0004}.meter small{font-size:12px;color:var(--muted);line-height:1.5}.meter small:first-child{font-size:11px;font-weight:700;letter-spacing:1px}.assistant-box,.history-card{background:#fff;border:1px solid var(--line);border-radius:14px;padding:20px;margin-top:17px}.assistant-box textarea{width:100%;min-height:76px;margin:12px 0;padding:10px;border:1px solid var(--line);border-radius:8px}.assistant-answer{margin-top:12px;padding:12px;border-radius:8px;background:#edf7f5;line-height:1.55;font-size:13px}.history-table{width:100%;border-collapse:collapse;font-size:12px}.history-table th,.history-table td{padding:9px;border-bottom:1px solid var(--line);text-align:left}.alarm-banner{display:none;margin:12px 0;padding:13px;border-radius:10px;background:#a93737;color:#fff;font-weight:700}.alarm-banner.visible{display:block}@media(max-width:760px){.meter-grid,.history-grid{grid-template-columns:1fr}.history-table{display:block;overflow:auto}}</style>`);

function addAdvancedViews() {
  document.head.insertAdjacentHTML('beforeend', `<style>
    .clinical-grid{display:grid!important;grid-template-columns:repeat(2,minmax(0,1fr))!important;gap:22px!important}
    .ecg-panel{display:block!important}.insight-card{display:flex!important}.meter-grid{display:none!important}
    .gauge-card,.vital-stack,.bp-panel{min-height:290px!important;padding:25px!important}
    .gauge-card{display:flex;flex-direction:column}.gauge{transform:scale(1.18);margin:36px auto 26px}.micro-chart{height:72px!important}
    .vital-stack{gap:10px}.compact-vital{padding:20px!important}.compact-vital strong{font-size:30px!important}
    .bp-panel h3{font-size:25px!important}.bp-panel p{font-size:13px!important}.ecg-panel{padding:25px!important}.ecg-trace{height:185px!important}
    @media(max-width:760px){.clinical-grid{grid-template-columns:1fr!important}.gauge{margin-left:auto}}
  </style>`);
  document.head.insertAdjacentHTML('beforeend', `<style>
    .gauge::before{content:'';position:absolute;z-index:3;left:calc(50% - 2px);bottom:0;width:4px;height:54px;border-radius:4px;background:#172d43;transform-origin:bottom center;transform:rotate(calc(-90deg + var(--gauge-value,0) * 1.8deg));transition:transform .45s ease}.gauge>div{display:none!important}.meter-number{text-align:center;font-size:25px;font-weight:700;margin:-2px 0 10px}.meter-number small{display:block;color:var(--muted);font-size:11px;font-weight:500;margin-top:2px}.bp-dual{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:17px}.bp-unit{text-align:center;color:var(--muted);font-size:10px;font-weight:700;letter-spacing:.8px}.bp-panel .gauge{width:115px;height:58px;margin:12px auto 0}.bp-panel .meter-number{font-size:21px}@media(max-width:760px){.bp-dual{gap:4px}.bp-panel .gauge{transform:scale(1)!important}}
  </style>`);
  const nav = document.querySelector('.sidebar nav');
  const bpPanel = document.querySelector('.bp-panel');
  if (bpPanel) bpPanel.innerHTML = '<div class="card-top"><span>BLOOD PRESSURE</span><b>ESTIMATED</b></div><div class="bp-dual"><article><div class="bp-unit">SYSTOLIC</div><div class="gauge" id="systolicGauge"><div></div></div><div class="meter-number" id="systolicValue">--<small>mmHg</small></div></article><article><div class="bp-unit">DIASTOLIC</div><div class="gauge" id="diastolicGauge"><div></div></div><div class="meter-number" id="diastolicValue">--<small>mmHg</small></div></article></div><div class="micro-chart" id="bpStatus"><span>Waiting for stable heart-rate and SpO₂ data</span></div>';
  [['hrGauge','hr','bpm'],['spo2Gauge','spo2','% SpO2']].forEach(([gaugeId,valueId,unit]) => { const gauge = $(gaugeId), value = $(valueId); if (gauge && value && !gauge.parentElement.querySelector('.meter-number')) { gauge.insertAdjacentElement('afterend', Object.assign(document.createElement('div'), {className:'meter-number'})); const holder = gauge.parentElement.querySelector('.meter-number'); holder.append(value); holder.insertAdjacentHTML('beforeend', `<small>${unit}</small>`); } });
  nav.insertAdjacentHTML('afterbegin', '<button class="nav-link" data-view="history"><i>o</i> Health history</button>');
  document.querySelector('[data-view="history"]').addEventListener('click', event => { event.preventDefault(); showView('history'); });
  const live = $('live');
  const tempLimit = $('alertSettingsForm').elements.temperature_high;
  if (tempLimit) { const unit = tempLimit.parentElement.querySelector('small'); if (unit) unit.textContent = '°F'; }
  const limitGrid = document.querySelector('#alertSettingsForm .threshold-groups > div:last-child .field-grid');
  if (limitGrid) limitGrid.insertAdjacentHTML('beforeend', '<label>Temperature low<input name="temperature_low" type="number" step=".1" required><small>°F</small></label><label>Systolic BP low<input name="systolic_low" type="number" required><small>mmHg</small></label><label>Diastolic BP low<input name="diastolic_low" type="number" required><small>mmHg</small></label>');
  live.insertAdjacentHTML('afterbegin', '<div id="alarmBanner" class="alarm-banner" role="alert">Critical reading detected — alarm active. Check the patient and notification delivery.</div>');
  const insights = $('insights');
  insights.insertAdjacentHTML('beforeend', '<article class="assistant-box"><p class="eyebrow">VIRTUAL HEALTH ASSISTANT</p><h3>Ask about a reading or symptom</h3><p>This assistant explains your connected information and helps you decide when to seek care. It does not diagnose or prescribe.</p><textarea id="healthQuestion" placeholder="Example: What does my oxygen reading mean?"></textarea><button id="askHealthAssistant" class="primary">Ask assistant</button><div id="assistantAnswer" class="assistant-answer" hidden></div></article>');
  document.querySelector('.page-area').insertAdjacentHTML('beforeend', '<section id="history" class="view workspace-view" hidden><div class="workspace-hero team-hero"><div><p class="eyebrow">LONGITUDINAL CARE RECORD</p><h2>Past vitals and screening results.</h2><p>Review sensor values over time and every saved research-screening estimate.</p></div></div><label class="device-picker">PATIENT<select id="historyPatient"></select></label><div id="historyContent" class="history-card">Select a patient to load their record.</div></section>');
  $('askHealthAssistant').onclick = askHealthAssistant;
}

function alarm() { try { const c = new AudioContext(); const o = c.createOscillator(); const g = c.createGain(); o.connect(g); g.connect(c.destination); o.frequency.value = 880; g.gain.value = .08; o.start(); setTimeout(() => { o.stop(); c.close(); }, 700); } catch (_) {} }
let alarmedAlert = 0;
function renderMeters(reading, settings) {
  const definitions = [
    ['Heart rate', reading.heart_rate, settings.heart_rate_low, settings.heart_rate_high, 'bpm'],
    ['Oxygen', reading.spo2, settings.spo2_low, 100, '%'],
    ['Temperature', reading.temperature_f, settings.temperature_low, settings.temperature_high, '°F'],
    ['Systolic BP', reading.systolic_bp, settings.systolic_low, settings.systolic_high, 'mmHg'],
    ['Diastolic BP', reading.diastolic_bp, settings.diastolic_low, settings.diastolic_high, 'mmHg']
  ].filter(([, value]) => Number.isFinite(value));
  let holder = $('meterGrid'); if (!holder) { $('live').insertAdjacentHTML('beforeend', '<section id="meterGrid" class="meter-grid"></section>'); holder = $('meterGrid'); }
  holder.innerHTML = definitions.map(([name,value,low,high,unit]) => { const bad = value < low || value > high; const position = Math.max(2, Math.min(98, (value - low) / Math.max(high - low, 1) * 100)); return `<article class="meter"><small>${name.toUpperCase()}</small><b>${Number(value).toFixed(1)} ${unit}</b><div class="meter-track" style="--position:${position}%"><i></i></div><small>${bad ? 'Outside your configured safe range' : `Target range: ${low}–${high} ${unit}`}</small></article>`; }).join('');
}
async function askHealthAssistant() { const question = $('healthQuestion').value.trim(); if (!question || !active) return; const output = $('assistantAnswer'); output.hidden = false; output.textContent = 'Reviewing the connected reading…'; try { const response = await json('/health-assistant', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({device_id:active, question})}); output.textContent = `${response.answer} ${response.safety_note}`; } catch (error) { output.textContent = error.message; } }
async function loadHistory() { try { const ps = await json('/patients'); $('historyPatient').innerHTML = ps.map(p => `<option value="${p.id}">${p.full_name}</option>`).join('') || '<option>No patient profiles</option>'; const load = async () => { const id = $('historyPatient').value; if (!id) return; const data = await json(`/patients/${id}/care-history?limit=1000`); const readings = data.readings.slice(-100).reverse(); const screens = data.screenings; $('historyContent').innerHTML = `<h3>${data.patient.full_name}'s vital history</h3><table class="history-table"><thead><tr><th>Time</th><th>Heart</th><th>Oxygen</th><th>Temperature</th><th>BP</th></tr></thead><tbody>${readings.map(r => `<tr><td>${new Date(r.timestamp).toLocaleString()}</td><td>${r.heart_rate ?? '--'} bpm</td><td>${r.spo2 ?? '--'}%</td><td>${r.temperature_f ?? '--'} °F</td><td>${r.systolic_bp ?? '--'}/${r.diastolic_bp ?? '--'}</td></tr>`).join('') || '<tr><td colspan="5">No wearable data linked to this patient.</td></tr>'}</tbody></table><h3>Saved screening results</h3><table class="history-table"><thead><tr><th>Time</th><th>Screen</th><th>Result</th><th>Probability</th></tr></thead><tbody>${screens.map(s => `<tr><td>${new Date(s.timestamp).toLocaleString()}</td><td>${s.task}</td><td>${s.screen_positive ? 'Screen positive' : 'Below threshold'}</td><td>${(s.probability * 100).toFixed(1)}%</td></tr>`).join('') || '<tr><td colspan="4">No screening predictions saved.</td></tr>'}</tbody></table>`; }; $('historyPatient').onchange = load; await load(); } catch (error) { $('historyContent').textContent = error.message; } }

const originalRenderMeters = renderMeters;
renderMeters = function(reading, settings) {
  originalRenderMeters(reading, settings);
  const systolic = reading.systolic_bp, diastolic = reading.diastolic_bp;
  const available = Number.isFinite(systolic) && Number.isFinite(diastolic);
  $('systolicValue').innerHTML = `${available ? Math.round(systolic) : '--'}<small>mmHg</small>`;
  $('diastolicValue').innerHTML = `${available ? Math.round(diastolic) : '--'}<small>mmHg</small>`;
  $('systolicGauge').style.setProperty('--gauge-value', available ? Math.max(0, Math.min(100, systolic / 200 * 100)) : 0);
  $('diastolicGauge').style.setProperty('--gauge-value', available ? Math.max(0, Math.min(100, diastolic / 140 * 100)) : 0);
  $('bpStatus').innerHTML = available
    ? `<span>${reading.blood_pressure_estimated ? 'Prototype estimate — confirm with a cuff; no BP alerts are sent.' : (systolic < settings.systolic_low || systolic > settings.systolic_high || diastolic < settings.diastolic_low || diastolic > settings.diastolic_high ? 'Outside configured range' : 'Within configured range')}</span>`
    : '<span>Waiting for stable heart-rate and SpO₂ data</span>';
};

const originalShowLive = showLive;
showLive = async function() { await originalShowLive(); if (!active) return; try { const [latest, settings, alerts] = await Promise.all([json(`/devices/${active}/latest`), json(`/devices/${active}/alert-settings`), json(`/alerts?limit=10&device_id=${active}`)]); renderMeters(latest, settings); const critical = alerts.find(a => a.severity === 'critical' && !a.acknowledged); $('alarmBanner').classList.toggle('visible', Boolean(critical)); if (critical && critical.id !== alarmedAlert) { alarmedAlert = critical.id; alarm(); } } catch (_) {} };

const originalLoadInsights = loadInsights;
loadInsights = async function() { await originalLoadInsights(); if (!active) return; try { const data = await json(`/devices/${active}/insights`); const entries = Object.entries(data.long_term_forecast); let panel = $('weeklyForecast'); if (!panel) { $('insightContent').insertAdjacentHTML('beforeend', '<article id="weeklyForecast" class="assistant-box"><p class="eyebrow">EXPERIMENTAL LONG-TERM OUTLOOK</p><h3>One and two week trend projection</h3><div id="weeklyForecastBody"></div></article>'); panel = $('weeklyForecast'); } $('weeklyForecastBody').innerHTML = entries.map(([metric, forecast]) => forecast.available ? `<p><b>${prettyMetric(metric)}:</b> now ${forecast.current}; 1 week ${forecast.one_week}; 2 weeks ${forecast.two_weeks} (${forecast.direction}).</p>` : `<p><b>${prettyMetric(metric)}:</b> ${forecast.reason}</p>`).join(''); } catch (_) {} };

document.head.insertAdjacentHTML('beforeend', `<style>
.profile-modal{position:fixed;inset:0;z-index:20;background:#12283a99;display:grid;place-items:center;padding:18px}.profile-modal[hidden]{display:none}.profile-card{width:min(700px,100%);max-height:90vh;overflow:auto;background:#fff;border-radius:17px;padding:26px}.profile-head{display:flex;align-items:center;gap:14px}.profile-photo{width:68px;height:68px;border-radius:50%;object-fit:cover;background:#dceef1}.doctor-patient{cursor:pointer}.doctor-patient:focus{outline:3px solid #78d4cb}.doctor-detail{margin-top:18px;padding:20px;border-radius:14px;background:#fff;border:1px solid var(--line)}.prediction-explanation{margin-top:14px;padding:14px;border-radius:10px;background:#edf7f5;color:#1b4d4b;line-height:1.55;font-size:12px}
</style>`);

function profileModal() {
  document.body.insertAdjacentHTML('beforeend', '<div id="profileModal" class="profile-modal" hidden><section class="profile-card"><button id="closeProfile" class="text-button">Close ×</button><div class="profile-head"><img id="profilePhotoPreview" class="profile-photo" alt="Profile photo"><div><p class="eyebrow">PATIENT PROFILE</p><h2>Edit personal details</h2></div></div><label>Choose patient<select id="profilePatient"></select></label><form id="profileForm" class="field-grid"><label>Full name<input name="full_name" required></label><label>Date of birth<input name="date_of_birth" type="date"></label><label>Sex<select name="sex"><option value="">Not specified</option><option value="1">Male</option><option value="2">Female</option></select></label><label>Phone<input name="phone"></label><label>Wearable ID<input name="device_id"></label><label>Family phone<input name="family_phone"></label><label>Doctor phone<input name="doctor_phone"></label><label>Photo<input id="profilePhoto" type="file" accept="image/*"></label><button class="primary" type="submit">Save changes</button></form><p id="profileMessage" class="form-message"></p></section></div>');
  $('closeProfile').onclick = () => $('profileModal').hidden = true;
  $('profilePatient').onchange = loadProfile;
  $('profilePhoto').onchange = event => { const file = event.target.files[0]; if (file) { const reader = new FileReader(); reader.onload = () => $('profilePhotoPreview').src = reader.result; reader.readAsDataURL(file); } };
  $('profileForm').onsubmit = saveProfile;
}
async function loadProfile() { const id = $('profilePatient').value; if (!id) return; const p = await json(`/patients/${id}`); ['full_name','date_of_birth','sex','phone','device_id','family_phone','doctor_phone'].forEach(key => { const input = $('profileForm').elements[key]; if (input) input.value = p[key] ?? ''; }); $('profilePhotoPreview').src = p.profile_photo || 'data:image/svg+xml,%3Csvg xmlns="http://www.w3.org/2000/svg" width="68" height="68"%3E%3Crect width="100%25" height="100%25" fill="%23dceef1"/%3E%3C/svg%3E'; }
async function openProfile(patientId) { const ps = await json('/patients'); $('profilePatient').innerHTML = ps.map(p => `<option value="${p.id}">${p.full_name}</option>`).join(''); if (patientId) $('profilePatient').value = patientId; await loadProfile(); $('profileModal').hidden = false; }
async function saveProfile(event) { event.preventDefault(); const id = $('profilePatient').value; const data = Object.fromEntries(new FormData(event.target)); Object.keys(data).forEach(key => { if (data[key] === '') data[key] = null; }); data.sex = data.sex === null ? null : Number(data.sex); const photo = $('profilePhoto').files[0]; if (photo) { data.profile_photo = await new Promise(resolve => { const reader = new FileReader(); reader.onload = () => resolve(reader.result); reader.readAsDataURL(photo); }); } try { await json(`/patients/${id}`, {method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}); $('profileMessage').textContent = 'Profile saved.'; patients(); } catch (error) { $('profileMessage').textContent = error.message; } }
async function doctorDetail(patientId) { const data = await json(`/patients/${patientId}/care-history?limit=30`); let panel = $('doctorDetail'); if (!panel) { $('doctorPatients').insertAdjacentHTML('afterend', '<article id="doctorDetail" class="doctor-detail"></article>'); panel = $('doctorDetail'); } const latest = data.readings.at(-1); panel.innerHTML = `<h3>${data.patient.full_name}</h3><p>Wearable: ${data.patient.device_id || 'Not linked'}</p><p>Latest: HR ${latest?.heart_rate ?? '--'} bpm · SpO₂ ${latest?.spo2 ?? '--'}% · Temperature ${latest?.temperature_f ?? '--'} °F</p><p>${data.screenings.length} saved research screen(s). <button class="text-button" id="openSelectedProfile">Open profile</button></p>`; $('openSelectedProfile').onclick = () => openProfile(patientId); }
const originalPatients = patients;
patients = async function() { await originalPatients(); try { const ps = await json('/patients'); document.querySelectorAll('.doctor-patient').forEach((card, index) => { card.tabIndex = 0; card.onclick = () => doctorDetail(ps[index].id); card.onkeydown = event => { if (event.key === 'Enter') doctorDetail(ps[index].id); }; }); } catch (_) {} };
profileModal();
document.querySelector('.avatar').style.cursor = 'pointer';
document.querySelector('.avatar').onclick = () => openProfile();

$('screenForm').onsubmit = async event => { event.preventDefault(); const data = Object.fromEntries(new FormData(event.target)); if (!data.patient_id) { $('predictionResult').textContent = 'Please select a patient first.'; return; } const task = data.task; delete data.task; Object.keys(data).forEach(key => data[key] = ['patient_id','sex','hypertension_reported'].includes(key) ? Number(data[key]) : Number(data[key])); const output = $('predictionResult'); output.textContent = 'Checking the trained model…'; try { const result = await json(`/patient-screening/${task}`, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}); output.innerHTML = `<b>${task.toUpperCase()} SCREEN: ${(result.probability * 100).toFixed(1)}%</b><div class="prediction-explanation"><b>${result.screen_positive ? 'What it means: above the study screening threshold.' : 'What it means: below the study screening threshold.'}</b><br>${result.explanation}<br><br><b>Recommended action:</b> ${result.next_step}<br><br><small>Model checked: ${result.model_check.selected_model}; training schema matched: ${result.model_check.schema_matched ? 'yes' : 'no'}; held-out AUROC: ${result.model_check.held_out_auroc?.toFixed(3) ?? 'not available'}.</small></div>`; } catch (error) { output.textContent = error.message; } };

$('screenForm').onsubmit = async event => {
  event.preventDefault();
  const data = Object.fromEntries(new FormData(event.target));
  if (!data.patient_id) { $('predictionResult').textContent = 'Please select a patient first.'; return; }
  const task = data.task; delete data.task;
  Object.keys(data).forEach(key => data[key] = Number(data[key]));
  const output = $('predictionResult'); output.textContent = 'Validating values and running the saved research model…';
  try {
    const result = await json(`/patient-screening/${task}`, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)});
    output.innerHTML = `<b>${task.toUpperCase()} RESEARCH SCREEN SCORE: ${(result.probability * 100).toFixed(1)}%</b><div class="prediction-explanation"><b>This is not a diagnosis or a future prediction.</b><br>${result.model_check.purpose}<br><br><b>Meaning:</b> ${result.explanation}<br><br><b>Next step:</b> ${result.next_step}<br><br><small>Saved model: ${result.model_check.selected_model}. Its input schema matched the training data. Held-out AUROC: ${result.model_check.held_out_auroc?.toFixed(3) ?? 'not available'}.</small></div>`;
  } catch (error) { output.textContent = `Please correct the form: ${error.message}`; }
};

addAdvancedViews();

// Native forms for the three locally trained models. They do not replace the
// existing clinical-input screen because each supplied dataset has its own
// feature schema.
const suppliedSchemas = {
  heart: [['age','Age'],['sex','Sex (1 male, 0 female)'],['cp','Chest-pain type (0–3)'],['trestbps','Resting BP (mmHg)'],['chol','Cholesterol (mg/dL)'],['fbs','Fasting blood sugar >120 (1 yes, 0 no)'],['restecg','Resting ECG result (0–2)'],['thalach','Maximum heart rate'],['exang','Exercise angina (1 yes, 0 no)'],['oldpeak','ST depression', '.1'],['slope','ST slope (0–2)'],['ca','Major vessels (0–4)'],['thal','Thalassemia code (0–3)']],
  diabetes: [['Pregnancies','Pregnancies'],['Glucose','Glucose (mg/dL)'],['BloodPressure','Diastolic BP (mmHg)'],['SkinThickness','Skin thickness (mm)'],['Insulin','Insulin (µU/mL)'],['BMI','BMI', '.1'],['DiabetesPedigreeFunction','Diabetes pedigree function', '.001'],['Age','Age']],
  stroke: [['gender','Gender (Male, Female, Other)','text'],['age','Age','.1'],['hypertension','Hypertension (1 yes, 0 no)'],['heart_disease','Heart disease (1 yes, 0 no)'],['ever_married','Ever married (Yes or No)','text'],['work_type','Work type (Private, Self-employed, Govt_job, children, Never_worked)','text'],['Residence_type','Residence type (Urban or Rural)','text'],['avg_glucose_level','Average glucose (mg/dL)', '.01'],['bmi','BMI', '.1'],['smoking_status','Smoking status (never smoked, formerly smoked, smokes, Unknown)','text']]
};
function renderSuppliedFields() {
  const task = $('suppliedTask').value;
  $('suppliedFields').innerHTML = suppliedSchemas[task].map(([name,label,kind]) => `<label>${label}<input name="${name}" type="${kind === 'text' ? 'text' : 'number'}" ${kind === 'text' ? '' : `step="${kind || '1'}"`} required></label>`).join('');
}
function addSuppliedPredictionPanel() {
  const host = $('prediction');
  const legacy = $('screenForm')?.closest('.screen-layout');
  if (legacy) {
    legacy.hidden = true;
    legacy.style.setProperty('display', 'none', 'important');
  }
  const hero = host.querySelector('.workspace-hero');
  if (hero) hero.innerHTML = '<div><p class="eyebrow">DISEASE PREDICTION</p><h2>Understand model-estimated health risk.</h2><p>Choose a disease model, enter the required features, and view the estimated risk percentage.</p></div><div class="workspace-step"><b>02</b><span>PREDICTION</span></div>';
  host.insertAdjacentHTML('beforeend', `<article class="form-card elevated-card" id="predictionLiveContext" style="margin-top:24px"><p class="eyebrow">LIVE WEARABLE CONTEXT</p><h3>Connected sensor readings</h3><p>Loading current wearable values…</p></article><section class="screen-layout" style="margin-top:24px"><form id="suppliedPredictionForm" class="form-card screening-form elevated-card"><div class="form-title"><span>01</span><div><h3>Prediction details</h3><p>Enter the features required by the selected disease model.</p></div></div><label>Prediction model<select id="suppliedTask"><option value="heart">Heart disease</option><option value="diabetes">Diabetes</option><option value="stroke">Stroke</option></select></label><div class="field-grid three" id="suppliedFields"></div><button class="primary submit">Calculate risk <span>→</span></button></form><aside class="result-panel screening-result"><p class="eyebrow">RISK PREDICTION</p><h3>Ready when you are.</h3><p id="suppliedPredictionResult">Choose a model and enter the requested health features.</p><div class="result-note"><b>Important</b><span>This estimate supports awareness and should not replace clinical advice.</span></div></aside></section>`);
  renderSuppliedFields(); $('suppliedTask').onchange = renderSuppliedFields;
  $('suppliedPredictionForm').onsubmit = async event => { event.preventDefault(); const features = Object.fromEntries(new FormData(event.target)); const task = $('suppliedTask').value; suppliedSchemas[task].forEach(([name,,kind]) => { if (kind !== 'text') features[name] = Number(features[name]); }); const output = $('suppliedPredictionResult'); output.textContent = 'Calculating risk…'; try { const result = await json(`/supplied-screening/${task}`, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({features})}); const risk = result.probability * 100; const band = risk < 20 ? 'lower estimated risk' : risk < 50 ? 'moderate estimated risk' : 'higher estimated risk'; output.innerHTML = `<b>${task.toUpperCase()} ESTIMATED RISK: ${risk.toFixed(1)}%</b><br><br><b>Risk explanation:</b> The model classifies these entered features as <b>${band}</b> in its training dataset. ${result.screen_positive ? 'The result is at or above the model’s default 50% threshold.' : 'The result is below the model’s default 50% threshold.'}<br><br><small>This is a model estimate, not a diagnosis. Discuss concerning symptoms or results with a qualified clinician.</small>`; } catch (error) { output.textContent = error.message; } };
}
async function loadPredictionSensorContext() {
  const panel = $('predictionLiveContext');
  if (!panel) return;
  if (!active) { panel.innerHTML = '<p class="eyebrow">LIVE WEARABLE CONTEXT</p><h3>No wearable selected</h3><p>Connect a wearable to see its latest sensor values here.</p>'; return; }
  try { const history = await json(`/devices/${active}/history?limit=1`); const row = history.at(-1) || {}; const value = (name, unit = '') => Number.isFinite(row[name]) ? `${Number(row[name]).toFixed(name === 'spo2' ? 1 : 0)}${unit}` : 'Not available'; panel.innerHTML = `<p class="eyebrow">LIVE WEARABLE CONTEXT</p><h3>Current sensor readings</h3><p>Heart rate: <b>${value('heart_rate', ' bpm')}</b> · SpO₂: <b>${value('spo2', '%')}</b> · Temperature: <b>${value('temperature_f', ' °F')}</b> · ECG: <b>${value('ecg')}</b></p><small>These values are displayed for context. They are not automatically used in disease predictions unless a model was trained with them.</small>`; } catch { panel.innerHTML = '<p class="eyebrow">LIVE WEARABLE CONTEXT</p><h3>Wearable data unavailable</h3><p>Send a live reading from the device and try again.</p>'; }
}
addSuppliedPredictionPanel();
devices().then(loadAlertSettings); patients(); loadAlerts(); setInterval(() => { if (active) { showLive(); loadAlerts(); } }, 5000);
