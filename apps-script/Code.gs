/** Smile Media Studio licensing backend. Keep PRIVATE_KEY only in Script Properties. */
const LICENSE_HEADERS = ['MachineID', 'Phone', 'FullName', 'Key', 'ActivatedAt', 'Status', 'LastCheckedAt', 'Plan', 'IssuedAt', 'ValidUntil', 'IsTrial'];

function onOpen() {
  SpreadsheetApp.getUi().createMenu('Smile Media Studio')
    .addItem('Khởi tạo / nâng cấp bảng license', 'setupLicenseSheet')
    .addSeparator()
    .addItem('Tạo key gói 30 ngày', 'create30DayKey')
    .addItem('Tạo key vĩnh viễn', 'createLifetimeKey')
    .addItem('Thu hồi key', 'revokeLicenseKey')
    .addItem('Chuyển key sang máy khác', 'transferLicenseKey')
    .addToUi();
}

function setupLicenseSheet() {
  const spreadsheet = SpreadsheetApp.getActiveSpreadsheet();
  PropertiesService.getScriptProperties().setProperty('SPREADSHEET_ID', spreadsheet.getId());
  let sheet = spreadsheet.getSheetByName('Licenses');
  if (!sheet) sheet = spreadsheet.insertSheet('Licenses');
  sheet.getRange(1, 1, 1, LICENSE_HEADERS.length).setValues([LICENSE_HEADERS]);
  sheet.setFrozenRows(1);
  SpreadsheetApp.getUi().alert('Bảng license đã sẵn sàng. PRIVATE_KEY phải nằm trong Script Properties.');
}

function doPost(e) {
  try {
    const request = JSON.parse((e.postData && e.postData.contents) || '{}');
    let result;
    if (request.action === 'startTrial') result = startTrial_(request);
    else if (request.action === 'activate') result = activate_(request);
    else if (request.action === 'check') result = check_(request);
    else result = { ok: false, error: 'Yêu cầu không hợp lệ.' };
    return json_(result);
  } catch (error) {
    const detail = error && error.message ? error.message : String(error);
    console.error('Smile Media license request failed:', detail);
    return json_({ ok: false, error: 'License backend error: ' + detail });
  }
}

function create30DayKey() { createKey_('30D'); }
function createLifetimeKey() { createKey_('LIFETIME'); }
function createKey_(plan) {
  const ui = SpreadsheetApp.getUi();
  const answer = ui.prompt('Tạo key ' + plan, 'Dán mã thiết bị (Device-XXXX-XXXX-XXXX-XXXX-XXXX):', ui.ButtonSet.OK_CANCEL);
  if (answer.getSelectedButton() !== ui.Button.OK) return;
  const id = answer.getResponseText().trim().toLowerCase();
  if (!/^(Device-[0-9A-F]{4}(-[0-9A-F]{4}){4}|Smile-[0-9A-F]{4}(-[0-9A-F]{4}){4}|[a-f0-9]{64})$/.test(id)) return ui.alert('Mã thiết bị không hợp lệ.');
  const key = 'Smile-' + Utilities.getUuid().replace(/-/g, '').toUpperCase().slice(0, 20).match(/.{4}/g).join('-');
  const now = new Date();
  licenseSheet_().appendRow([id, '', '', key, '', 'ISSUED', '', plan, now.toISOString(), '', false]);
  ui.alert('Key ' + plan + ' đã tạo:\n' + key);
}

function startTrial_(request) {
  const machineId = clean_(request.machineId, 64);
  if (!/^(Device-[0-9A-F]{4}(-[0-9A-F]{4}){4}|Smile-[0-9A-F]{4}(-[0-9A-F]{4}){4}|[a-f0-9]{64})$/.test(machineId)) return { ok: false, error: 'Mã thiết bị không hợp lệ.' };
  const lock = LockService.getScriptLock();
  lock.waitLock(10000);
  try {
    if (hasPaidLicense_(machineId)) return { ok: false, error: 'Thiết bị này đã có key trả phí. Hãy nhập key của gói đã mua.' };
    const existing = findTrial_(machineId);
    if (existing) {
      const expiry = new Date(existing.validUntil).getTime();
      if (existing.status !== 'ACTIVE' || !Number.isFinite(expiry) || expiry <= Date.now()) {
        return { ok: false, error: 'Thiết bị này đã dùng hết 7 ngày trải nghiệm. Vui lòng mua gói 30 ngày hoặc vĩnh viễn.' };
      }
      return signedLicense_(machineId, 'active', 'TRIAL', new Date(expiry).toISOString());
    }
    const now = new Date();
    const expiry = new Date(now.getTime() + 7 * 24 * 60 * 60 * 1000);
    const key = 'Smile-' + Utilities.getUuid().replace(/-/g, '').toUpperCase().slice(0, 20).match(/.{4}/g).join('-');
    licenseSheet_().appendRow([machineId, '', '', key, now.toISOString(), 'ACTIVE', now.toISOString(), 'TRIAL', now.toISOString(), expiry.toISOString(), true]);
    return signedLicense_(machineId, 'active', 'TRIAL', expiry.toISOString());
  } finally { lock.releaseLock(); }
}

function activate_(request) {
  const machineId = clean_(request.machineId, 64);
  const key = clean_(request.key, 128);
  const fullName = clean_(request.fullName, 120);
  const phone = clean_(request.phone, 32);
  if (!/^(Device-[0-9A-F]{4}(-[0-9A-F]{4}){4}|Smile-[0-9A-F]{4}(-[0-9A-F]{4}){4}|[a-f0-9]{64})$/.test(machineId) || !key || !fullName || !phone) return { ok: false, error: 'Thiếu hoặc sai thông tin kích hoạt.' };
  const lock = LockService.getScriptLock(); lock.waitLock(10000);
  try {
    const found = findKey_(key);
    if (!found) return { ok: false, error: 'Key không tồn tại.' };
    if (found.machineId !== machineId) return { ok: false, error: 'Key không được cấp cho thiết bị này.' };
    if (found.status === 'REVOKED') return { ok: false, error: 'Key đã bị thu hồi.' };
    const plan = found.plan || '30D';
    if (!['30D', 'LIFETIME'].includes(plan)) return { ok: false, error: 'Gói key không hợp lệ.' };
    const now = new Date();
    let expiry = found.validUntil ? new Date(found.validUntil) : null;
    if (plan === '30D' && !expiry) expiry = new Date(now.getTime() + 30 * 24 * 60 * 60 * 1000);
    if (plan === '30D' && expiry.getTime() <= Date.now()) return { ok: false, error: 'Key 30 ngày đã hết hạn.' };
    const validUntil = plan === 'LIFETIME' ? '' : expiry.toISOString();
    found.sheet.getRange(found.row, 2, 1, 10).setValues([[phone, fullName, key, now.toISOString(), 'ACTIVE', now.toISOString(), plan, found.issuedAt || now.toISOString(), validUntil, false]]);
    return signedLicense_(machineId, 'active', plan, validUntil);
  } finally { lock.releaseLock(); }
}

function check_(request) {
  const machineId = clean_(request.machineId, 64);
  let found;
  if (request.trial) found = findTrial_(machineId);
  else found = findKey_(clean_(request.key, 128));
  if (!found || found.machineId !== machineId) return { ok: false, error: 'Key hoặc mã thiết bị không hợp lệ.' };
  const plan = found.plan || '30D';
  const expiry = found.validUntil ? new Date(found.validUntil) : null;
  const expired = plan !== 'LIFETIME' && (!expiry || !Number.isFinite(expiry.getTime()) || expiry.getTime() <= Date.now());
  const status = found.status === 'ACTIVE' && !expired ? 'active' : found.status === 'REVOKED' ? 'revoked' : 'expired';
  if (status === 'active') found.sheet.getRange(found.row, 7).setValue(new Date().toISOString());
  return signedLicense_(machineId, status, plan, found.validUntil || '');
}

function revokeLicenseKey() {
  const ui = SpreadsheetApp.getUi();
  const answer = ui.prompt('Thu hồi key', 'Dán key cần thu hồi:', ui.ButtonSet.OK_CANCEL);
  if (answer.getSelectedButton() !== ui.Button.OK) return;
  const found = findKey_(answer.getResponseText().trim());
  if (!found) return ui.alert('Không tìm thấy key.');
  found.sheet.getRange(found.row, 6).setValue('REVOKED');
  ui.alert('Đã thu hồi key. Thiết bị sẽ nhận trạng thái mới ở lần kiểm tra máy chủ tiếp theo.');
}

function transferLicenseKey() {
  const ui = SpreadsheetApp.getUi();
  const keyAnswer = ui.prompt('Chuyển key', 'Dán key:', ui.ButtonSet.OK_CANCEL);
  if (keyAnswer.getSelectedButton() !== ui.Button.OK) return;
  const found = findKey_(keyAnswer.getResponseText().trim());
  if (!found || found.plan === 'TRIAL') return ui.alert('Không tìm thấy key trả phí hợp lệ.');
  const machineAnswer = ui.prompt('Chuyển key', 'Dán mã thiết bị mới (Device-XXXX-XXXX-XXXX-XXXX-XXXX):', ui.ButtonSet.OK_CANCEL);
  if (machineAnswer.getSelectedButton() !== ui.Button.OK) return;
  const id = machineAnswer.getResponseText().trim().toLowerCase();
  if (!/^(Device-[0-9A-F]{4}(-[0-9A-F]{4}){4}|Smile-[0-9A-F]{4}(-[0-9A-F]{4}){4}|[a-f0-9]{64})$/.test(id)) return ui.alert('Mã thiết bị không hợp lệ.');
  found.sheet.getRange(found.row, 1).setValue(id);
  found.sheet.getRange(found.row, 5, 1, 6).setValues([['', 'ISSUED', '', found.plan, found.issuedAt || new Date().toISOString(), found.validUntil || '']]);
  found.sheet.getRange(found.row, 11).setValue(false);
  ui.alert('Đã chuyển key sang thiết bị mới.');
}

function signedLicense_(machineId, status, plan, validUntil) {
  const payload = JSON.stringify({ schemaVersion: 1, machineId: machineId, status: status, plan: plan, issuedAt: new Date().toISOString(), validUntil: validUntil || null });
  const privateKey = PropertiesService.getScriptProperties().getProperty('PRIVATE_KEY');
  if (!privateKey) throw new Error('PRIVATE_KEY is not configured in Script Properties.');
  const normalized = String(privateKey).replace(/\\r\\n/g, '\n').replace(/\\n/g, '\n').replace(/\r\n?/g, '\n').trim().replace(/^['"]|['"]$/g, '');
  const match = normalized.match(/-----BEGIN PRIVATE KEY-----([\s\S]*?)-----END PRIVATE KEY-----/);
  if (!match) throw new Error('PRIVATE_KEY must be a full PKCS#8 PEM.');
  const body = match[1].replace(/\s+/g, '');
  if (!/^[A-Za-z0-9+/]+={0,2}$/.test(body)) throw new Error('PRIVATE_KEY contains invalid PEM characters.');
  const pem = '-----BEGIN PRIVATE KEY-----\n' + body.match(/.{1,64}/g).join('\n') + '\n-----END PRIVATE KEY-----';
  const signature = Utilities.computeRsaSignature(Utilities.RsaAlgorithm.RSA_SHA_256, payload, pem, Utilities.Charset.UTF_8);
  return { ok: true, payload: payload, signature: Utilities.base64Encode(signature) };
}

function findKey_(key) {
  if (!key) return null;
  const sheet = licenseSheet_(), rows = sheet.getDataRange().getValues();
  for (let i = 1; i < rows.length; i++) {
    if (String(rows[i][3]).trim() === key) return rowInfo_(sheet, i + 1, rows[i]);
  }
  return null;
}
function findTrial_(machineId) {
  const sheet = licenseSheet_(), rows = sheet.getDataRange().getValues();
  for (let i = 1; i < rows.length; i++) {
    const row = rows[i];
    if (String(row[0]).trim().toLowerCase() === machineId && (String(row[7]).toUpperCase() === 'TRIAL' || row[10] === true)) return rowInfo_(sheet, i + 1, row);
  }
  return null;
}
function hasPaidLicense_(machineId) {
  const rows = licenseSheet_().getDataRange().getValues();
  for (let i = 1; i < rows.length; i++) {
    const row = rows[i];
    const plan = String(row[7] || '').trim().toUpperCase();
    const status = String(row[5] || '').trim().toUpperCase();
    if (String(row[0]).trim().toLowerCase() === machineId && ['30D', 'LIFETIME'].includes(plan) && ['ISSUED', 'ACTIVE'].includes(status)) return true;
  }
  return false;
}
function rowInfo_(sheet, row, values) {
  return { sheet: sheet, row: row, machineId: String(values[0]).trim().toLowerCase(), key: String(values[3] || ''), status: String(values[5] || '').trim().toUpperCase(), plan: String(values[7] || '').trim().toUpperCase(), issuedAt: values[8] ? new Date(values[8]).toISOString() : '', validUntil: values[9] ? new Date(values[9]).toISOString() : '' };
}
function licenseSheet_() {
  const id = PropertiesService.getScriptProperties().getProperty('SPREADSHEET_ID');
  if (!id) throw new Error('Initialize the license sheet first.');
  const sheet = SpreadsheetApp.openById(id).getSheetByName('Licenses');
  if (!sheet) throw new Error('Licenses sheet is missing.');
  if (sheet.getLastColumn() < LICENSE_HEADERS.length) sheet.getRange(1, 1, 1, LICENSE_HEADERS.length).setValues([LICENSE_HEADERS]);
  return sheet;
}
function clean_(value, maxLength) { return String(value || '').trim().slice(0, maxLength); }
function json_(value) { return ContentService.createTextOutput(JSON.stringify(value)).setMimeType(ContentService.MimeType.JSON); }
