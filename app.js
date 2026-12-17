const el = id => document.getElementById(id);
const stages = {
  created: ['Provizyon bekliyor', 'Provizyon al', 'authorize'],
  authorized: ['Provizyon alındı', 'Tahsil et', 'simulate'],
  paid: ['Tahsil edildi', 'İade et', 'refund'],
  refunded: ['İade edildi']
};
const money = new Intl.NumberFormat('tr-TR', {style:'currency', currency:'TRY'});
let isStore = false;
let activeFilter = '';
let catalog = [];
let checkoutId = null;

function showCatalog(products) {
  catalog = products;
  el('catalog').replaceChildren();
  for (const product of catalog) {
    const card = document.createElement('article');
    card.className = 'product';
    const name = document.createElement('h3');
    name.textContent = product.name;
    const description = document.createElement('p');
    description.className = 'hint';
    description.textContent = product.description;
    const quantity = document.createElement('input');
    quantity.type = 'number';
    quantity.min = 0;
    quantity.max = 20;
    quantity.value = quantity.defaultValue = '0';
    quantity.id = 'qty-' + product.sku;
    quantity.setAttribute('aria-label', product.name + ' adedi');
    quantity.oninput = () => { checkoutId = null; updateCart(); };
    const price = document.createElement('label');
    price.append(money.format(product.unit_minor / 100), quantity);
    card.append(name, description, price);
    el('catalog').append(card);
  }
  updateCart();
}

function updateCart() {
  const total = catalog.reduce((subtotal, product) =>
    subtotal + product.unit_minor * Number(el('qty-' + product.sku).value), 0);
  el('cart-total').textContent = 'Sepet toplamı · ' + money.format(total / 100);
  el('checkout').disabled = total === 0;
}
function message(text, error = false) {
  el('feedback').textContent = text;
  el('feedback').classList.toggle('error', error);
}
function disconnect() {
  activeFilter = '';
  isStore = false;
  checkoutId = null;
  for (const id of ['signin','filter','create']) el(id).reset();
  el('detail').close();
  el('receipt-data').replaceChildren();
  el('rows').replaceChildren();
  el('desk').hidden = el('exit').hidden = el('account-label').hidden = true;
  el('account-label').textContent = '';
  el('page-title').textContent = 'SecurePayment';
  el('login').hidden = false;
}
async function request(path, method = 'GET', data) {
  const headers = {'X-Requested-With': 'SecurePayment'};
  if (data) headers['Content-Type'] = 'application/json';
  const response = await fetch(path, {method, headers, credentials: 'same-origin', body: JSON.stringify(data)});
  if (response.status === 401) {
    if (path === '/session' && method === 'POST') throw Error('Kullanıcı adı veya parola hatalı.');
    disconnect();
    throw Error('Oturum sona erdi. Lütfen yeniden giriş yap.');
  }
  if (response.status === 429) {
    throw Error('Giriş sınırına ulaştın. ' + response.headers.get('Retry-After') + ' saniye sonra tekrar dene.');
  }
  const result = await response.json();
  if (!response.ok) {
    if (response.status === 409) throw Error(data ? 'Bu referans başka bir tutarla kullanılmış.' : 'İşlemin durumu değişmiş. Listeyi tekrar getir.');
    throw Error(result.error || 'İstek tamamlanamadı.');
  }
  return {result, status:response.status};
}
async function run(task) {
  if (document.querySelector('main').inert) return;
  const main = document.querySelector('main');
  main.inert = el('exit').disabled = true;
  message('');
  try { await task(); }
  catch (error) { message(error instanceof TypeError ? 'Sunucuya ulaşılamadı. Bağlantıyı kontrol et.' : error.message, true); }
  finally { main.inert = el('exit').disabled = false; }
}
function showReceipt(detail) {
  const fields = {'Sipariş referansı':detail.reference, 'İşlem numarası':detail.id,
    'Sipariş hesabı':detail.owner, 'Tutar':money.format(detail.amount_minor / 100),
    'Durum':stages[detail.status][0]};
  if (detail.items) fields['Ürünler'] = detail.items.map(item =>
    item.quantity + ' × ' + item.name + ' (' + money.format(item.unit_minor / 100) + ')').join('\n');
  const details = el('receipt-data');
  details.replaceChildren();
  for (const [name, value] of Object.entries(fields)) {
    const term = document.createElement('dt');
    const description = document.createElement('dd');
    term.textContent = name;
    description.textContent = value;
    details.append(term, description);
  }
  if (Object.hasOwn(detail, 'note')) {
    const term = document.createElement('dt');
    term.textContent = 'Sipariş notu';
    const note = document.createElement('dd');
    note.id = 'receipt-note';
    note.className = 'order-note';
    // Context-aware output encoding: textContent writes the note as DOM text,
    // so any HTML in a customer-supplied note is shown literally, never parsed.
    note.textContent = detail.note;
    details.append(term, note);
  }
  el('detail').showModal();
}
async function list(reference) {
  const query = reference ? '?' + new URLSearchParams({reference}) : '';
  const {result} = await request('/payments' + query);
  if (!reference && isStore) {
    const totals = {pending:0, net:0, returned:0};
    for (const payment of result) {
      const group = {created:'pending', authorized:'pending', paid:'net', refunded:'returned'}[payment.status];
      totals[group] += payment.amount_minor;
    }
    for (const [id, minor] of Object.entries(totals)) el(id).textContent = money.format(minor / 100);
  }
  activeFilter = reference;
  el('all').hidden = !reference;
  el('rows').replaceChildren();
  el('empty').textContent = result.length ? '' : reference ? 'Bu referansa ait işlem bulunamadı.' : 'Henüz ödeme kaydı yok.';
  for (const payment of result) {
    const row = el('rows').insertRow();
    const [status, label, action] = stages[payment.status];
    const referenceButton = document.createElement('button');
    referenceButton.className = 'receipt';
    referenceButton.textContent = payment.reference;
    referenceButton.onclick = () => run(async () => {
      const {result: detail} = await request('/payments/' + payment.id);
      showReceipt(detail);
    });
    row.insertCell().append(referenceButton);
    for (const value of [money.format(payment.amount_minor / 100), status]) row.insertCell().textContent = value;
    if (!isStore) continue;
    const cell = row.insertCell();
    if (!action) continue;
    const button = document.createElement('button');
    button.textContent = label;
    button.onclick = () => run(async () => {
      if (action === 'refund' && !confirm(payment.reference + ' için ' + money.format(payment.amount_minor / 100) + ' iade edilsin mi?')) return;
      const {result} = await request('/payments/' + payment.id + '/' + action, 'POST');
      const previousFilter = activeFilter;
      await list('');
      if (previousFilter) await list(previousFilter);
      message(payment.reference + ' · ' + stages[result.status][0]);
    });
    cell.append(button);
  }
}
function onSubmit(id, task) {
  el(id).onsubmit = event => { event.preventDefault(); run(task); };
}
onSubmit('signin', async () => {
  const credentials = {name: el('username').value.trim(), password: el('password').value};
  el('password').value = '';
  const {result: session} = await request('/session', 'POST', credentials);
  isStore = session.role === 'store';
  if (!isStore) {
    const {result: products} = await request('/catalog');
    showCatalog(products);
  }
  await list('');
  el('page-title').textContent = isStore ? 'Mağaza paneli' : 'Kırtasiye mağazası';
  el('list-title').textContent = isStore ? 'Tahsilat işlemleri' : 'Siparişlerim';
  el('account-label').textContent = session.name;
  el('account-label').hidden = false;
  el('shop').hidden = isStore;
  el('store-summary').hidden = el('action-heading').hidden = !isStore;
  el('login').hidden = true;
  el('desk').hidden = el('exit').hidden = false;
});
onSubmit('create', async () => {
  const quantities = {};
  for (const product of catalog) {
    const quantity = Number(el('qty-' + product.sku).value);
    if (quantity > 0) quantities[product.sku] = quantity;
  }
  checkoutId ??= crypto.randomUUID().replaceAll('-', '');
  const {result} = await request('/orders', 'POST', {checkout_id: checkoutId, quantities, note: el('order-note').value});
  await list('');
  el('filter').reset();
  el('create').reset();
  checkoutId = null;
  updateCart();
  message(result.reference + ' numaralı sipariş oluşturuldu.');
});
onSubmit('filter', () => list(el('search').value.trim()));
el('all').onclick = () => run(async () => { await list(''); el('filter').reset(); });
el('refresh').onclick = () => run(() => list(activeFilter));
el('exit').onclick = () => run(async () => { await request('/logout', 'POST'); disconnect(); message('Oturum kapatıldı.'); });

el('order-note').oninput = () => { checkoutId = null; };
