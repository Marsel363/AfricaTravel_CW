const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const {setImmediate: flush, setTimeout: wait} = require('node:timers/promises');
const source = fs.readFileSync(require.resolve('../static/js/explore.js'), 'utf8');

// Только операции DOM, используемые каталогом. Вёрстку проверяем в браузере.
class Element {
    constructor(tag) {
        this.tagName = tag.toUpperCase();
        this.dataset = {};
        this.children = [];
        this.events = {};
    }
    append(...items) { this.children.push(...items); }
    replaceChildren(...items) { this.children = items; }
    setAttribute(key, value) { this[key] = value; }
    addEventListener(type, handler) { this.events[type] = handler; }
    emit(type = 'click', target = this) { this.events[type]({target, preventDefault() {}}); }
    querySelectorAll(selector) {
        assert.equal(selector, '[data-tour-id]');
        return this.children;
    }
}

function setup(search = '') {
    const nodes = {};
    const get = id => nodes[id] ??= new Element('div');
    const root = get('root');
    root.querySelector = selector => get(selector.slice('#explore-'.length));
    root.dataset = {listUrl: '/api/v1/tours/', detailUrl: '/api/v1/tours/0/'};
    const form = get('filters');
    form.elements = {namedItem(key) { return this[key] ??= new Element('input'); }};
    form.checkValidity = () => true;
    const location = new URL('/tours/' + search, 'http://localhost');
    const requests = [];
    vm.runInNewContext(source, {
        document: {querySelector: () => root, createElement: tag => new Element(tag)},
        window: new Element('window'), matchMedia: () => ({matches: false}),
        history: {replaceState: (_, unused, path) => location.href = new URL(path, location)},
        location, URLSearchParams, AbortController, clearTimeout,
        setTimeout: (fn, ms) => setTimeout(fn, ms).unref(),
        // Разрешаем вернуть даже отменённый ответ для проверки гонок.
        fetch: (url, {signal}) => new Promise((resolve, reject) => {
            requests.push({url: new URL(url, location), signal, reject,
                async reply(data) {
                    resolve({ok: true, json: async () => data});
                    await flush();
                }});
        })
    }, {filename: 'explore.js'});
    const title = () => get('detail-content').children.find(e => e.tagName === 'H3')?.textContent;
    return {get, form, location, requests, title};
}

const tour = id => ({id, title: 'Тур ' + id, price: 100, country: {name: 'Кения'}});
const data = (ids = [1, 2], page = 1) => ({
    results: ids.map(tour), count: ids.length, page, pages: 2,
    filters: {countries: [], categories: []}
});

test('Загрузка списка и первой карточки', async () => {
    const {requests, get, title} = setup();
    assert.equal(get('results')['aria-busy'], 'true');
    await requests[0].reply(data());
    assert.equal(get('results')['aria-busy'], 'false');
    assert.equal(requests[1].url.pathname, '/api/v1/tours/1/');
    await requests[1].reply(tour(1));
    assert.equal(title(), 'Тур 1');
});

test('Восстановление условий и выбора из URL', async () => {
    const {requests, form} = setup('?search=test&page=2&selected=4&ordering=departure');
    assert.equal(form.elements.search.value, 'test');
    assert.equal(requests[0].url.searchParams.get('ordering'), 'departure');
    assert.equal(requests[0].url.searchParams.has('page'), false);
    await requests[0].reply(data([3, 4], 2));
    assert.equal(requests[1].url.pathname, '/api/v1/tours/4/');
});

test('Пустой ответ убирает прежнюю карточку', async () => {
    const {requests, get, title} = setup();
    await requests[0].reply(data());
    await requests[1].reply(tour(1));
    assert.equal(title(), 'Тур 1');
    get('refresh').emit();
    await requests[2].reply(data([]));
    assert.equal(title(), undefined);
    assert.equal(get('status').textContent, 'Нет совпадений');
});

test('Повтор после ошибки сети', async () => {
    const {requests, get} = setup();
    requests[0].reject(new Error('offline'));
    await flush();
    get('message').children.at(-1).emit();
    await requests[1].reply(data());
    assert.equal(get('list').children.length, 2);
});

test('Повтор загрузки подробностей сохраняет список', async () => {
    const {requests, get, title} = setup();
    await requests[0].reply(data());
    requests[1].reject(new Error('offline'));
    await flush();
    assert.equal(get('list').children.length, 2);
    get('detail-content').children.at(-1).emit();
    await requests[2].reply(tour(1));
    assert.equal(title(), 'Тур 1');
});

test('Поздний ответ списка игнорируется', async () => {
    const {requests, get} = setup();
    get('refresh').emit();
    await requests[1].reply(data([3]));
    await requests[0].reply(data());
    assert.equal(get('list').children.length, 1);
    assert.equal(requests.length, 3);
});

test('Поздний ответ карточки не меняет последний выбор', async () => {
    const {requests, get, title} = setup();
    await requests[0].reply(data());
    get('list').children[1].emit();
    await requests[2].reply(tour(2));
    await requests[1].reply(tour(1));
    assert.equal(title(), 'Тур 2');
});

test('Быстрый ввод сразу отменяет запрос и отправляет только последний текст', async () => {
    const {requests, form} = setup();
    for (const value of ['К', 'Ке', 'Кения']) {
        form.elements.search.value = value;
        form.emit('input', form.elements.search);
    }
    assert.ok(requests[0].signal.aborted);
    assert.equal(requests.length, 1);
    await wait(350);
    assert.equal(requests.length, 2);
    assert.equal(requests[1].url.searchParams.get('search'), 'Кения');
});

test('Все туры в одном списке, сортировка и сброс к популярным', async () => {
    const {requests, form, get, location} = setup();
    assert.equal(requests[0].url.searchParams.get('ordering'), 'popular');
    await requests[0].reply(data([3, 1, 2, 4, 7, 8, 5, 6, 9]));
    assert.equal(get('list').children.length, 9);
    form.elements.ordering.value = 'price';
    form.emit('change', new Element('select'));
    await wait(10);
    assert.equal(requests[2].url.searchParams.get('ordering'), 'price');
    assert.equal(requests[2].url.searchParams.has('page'), false);
    form.emit('reset');
    assert.equal(form.elements.ordering.value, 'popular');
    assert.equal(location.searchParams.has('ordering'), false);
});
