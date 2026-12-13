// LOEV v5 WebAssembly Web Worker (0 external dependencies)
const encoder = new TextEncoder();
const decoder = new TextDecoder();

let wasm = null;
let readyPromise = null;

async function initEngine() {
  const imports = {
    env: {
      js_now_ms: () => performance.now(),
    },
  };

  const wasmResp = await fetch('./loev_wasm.wasm');
  if (!wasmResp.ok) throw new Error('WASM yuklenemedi: ' + wasmResp.status);
  const wasmBytes = await wasmResp.arrayBuffer();
  const instantiated = await WebAssembly.instantiate(wasmBytes, imports);
  wasm = instantiated.instance.exports;

  // Load 512-NNUE weights (Stockfish 19 distilled)
  const nnueResp = await fetch('./loev_v1.nnue');
  if (nnueResp.ok) {
    const nnueBytes = new Uint8Array(await nnueResp.arrayBuffer());
    const ptr = wasm.wasm_alloc(nnueBytes.length);
    new Uint8Array(wasm.memory.buffer, ptr, nnueBytes.length).set(nnueBytes);
    const ok = wasm.wasm_init_nnue(ptr, nnueBytes.length);
    wasm.wasm_dealloc(ptr, nnueBytes.length);
    if (!ok) console.warn('[LOEV-WASM] NNUE header load failed, using PeSTO fallback');
  }
}

function ensureReady() {
  if (!readyPromise) readyPromise = initEngine();
  return readyPromise;
}

function callWasmApi(path, payload) {
  const pathBytes = encoder.encode(path);
  const bodyBytes = encoder.encode(JSON.stringify(payload || {}));

  const pPtr = wasm.wasm_alloc(pathBytes.length);
  new Uint8Array(wasm.memory.buffer, pPtr, pathBytes.length).set(pathBytes);

  const bPtr = wasm.wasm_alloc(bodyBytes.length);
  new Uint8Array(wasm.memory.buffer, bPtr, bodyBytes.length).set(bodyBytes);

  const packed = wasm.wasm_api(pPtr, pathBytes.length, bPtr, bodyBytes.length);
  wasm.wasm_dealloc(pPtr, pathBytes.length);
  wasm.wasm_dealloc(bPtr, bodyBytes.length);

  const u64 = BigInt.asUintN(64, packed);
  const outPtr = Number(u64 >> 32n);
  const outLen = Number(u64 & 0xffffffffn);
  const jsonStr = decoder.decode(new Uint8Array(wasm.memory.buffer, outPtr, outLen));
  return JSON.parse(jsonStr);
}

self.onmessage = async (ev) => {
  const { id, path, payload } = ev.data || {};
  try {
    await ensureReady();
    const data = callWasmApi(path, payload);
    self.postMessage({ id, ok: true, data });
  } catch (err) {
    self.postMessage({ id, ok: false, error: String(err) });
  }
};
