// يختبر منطق ذاكرة كل محادثة (من كود الصفحة الفعلي بـ webapp.py) بدون متصفح.
const fs = require('fs'), path = require('path'), assert = require('assert');
const src = fs.readFileSync(path.join(__dirname, '..', 'webapp.py'), 'utf8');
const a = src.indexOf('const CMEM_MAX=60;'), b = src.indexOf('function updateMemUI(){');
assert(a > 0 && b > a, 'ما لقيت كود ذاكرة المحادثة');
const secretFn = src.slice(src.indexOf('function hasSecretPattern(txt){'), src.indexOf('function selectRelevantMemoryForRequest('));
const body = src.slice(a, b);

const RynMem = require('../ryn_memory.js');
const store = { cur: 'c1', chats: [{ id: 'c1', msgs: [] }, { id: 'c2', msgs: [] }] };
const calls = { save: 0, toast: [], global: [] };
const env = {
  window: { RynMem }, store, localStorage: { _d: {}, getItem(k) { return this._d[k] || null; }, setItem(k, v) { this._d[k] = String(v); } },
  curChat: () => store.chats.find(c => c.id === store.cur), saveStore: () => calls.save++, saveToIndexedDB: () => {},
  updateMemUI: () => {}, toast: m => calls.toast.push(m), addMemFact: t => { calls.global.push(t); return true; },
  selectRelevantMemoryForRequest: () => base,
};
let base = { enabled: true, local_only: true, name: 'ح', custom: '', facts: ['عام: بحب بايثون'] };
const factory = new Function(...Object.keys(env), secretFn + body + '; return {addChatFact,addAutoFact,memoryForRequest,chatMemFacts,memScope};');
const m = factory(...Object.values(env));

// 1) كل محادثة لها ذاكرتها
assert(m.addChatFact(store.chats[0], 'مشروعي اسمو متجر الورد'));
assert(m.addChatFact(store.chats[1], 'مشروعي رحلة لتركيا'));
assert.deepStrictEqual(store.chats[0].cmem, ['مشروعي اسمو متجر الورد']);
assert.deepStrictEqual(store.chats[1].cmem, ['مشروعي رحلة لتركيا']);

// 2) ما في تكرار ولا أسرار
assert(!m.addChatFact(store.chats[0], 'مشروعي اسمو متجر الورد'));
assert(!m.addChatFact(store.chats[0], 'password: hunter2secret'));
assert.strictEqual(store.chats[0].cmem.length, 1);

// 3) الطلب بياخد ذاكرة المحادثة الحالية + العامة، وما بيخلط المحادثات
let r = m.memoryForRequest('شو اسم مشروعي؟');
assert(r.facts.includes('مشروعي اسمو متجر الورد'));
assert(r.facts.includes('عام: بحب بايثون'));
assert(!r.facts.includes('مشروعي رحلة لتركيا'));
store.cur = 'c2';
r = m.memoryForRequest('شو اسم مشروعي؟');
assert(r.facts.includes('مشروعي رحلة لتركيا') && !r.facts.includes('مشروعي اسمو متجر الورد'));

// 4) الحفظ التلقائي: افتراضياً بالمحادثة، وبالإعداد "global" بالعامة
assert.strictEqual(m.memScope(), 'chat');
assert(m.addAutoFact('معلومة جديدة بالمحادثة', store.chats[1]));
assert.strictEqual(calls.global.length, 0);
env.localStorage.setItem('ryn_mem_scope', 'global');
assert(m.addAutoFact('معلومة عامة'));
assert.deepStrictEqual(calls.global, ['معلومة عامة']);

// 5) ذاكرة معطّلة = ما بنبعت شي من المحادثة كمان
base = { enabled: false, facts: [] };
r = m.memoryForRequest('أي شي');
assert.strictEqual(r.enabled, false);
assert.deepStrictEqual(r.facts, []);
console.log('chat memory harness OK');
