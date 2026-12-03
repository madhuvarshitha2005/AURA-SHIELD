import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// Node 25 disables jsdom's implicit Web Storage unless it is started with
// --localstorage-file. Keep the tests deterministic without changing the
// browser implementation used by the application.
function createStorage() {
  let values = new Map();
  return {
    get length() { return values.size; },
    key(index) { return [...values.keys()][index] ?? null; },
    getItem(key) { return values.get(String(key)) ?? null; },
    setItem(key, value) { values.set(String(key), String(value)); },
    removeItem(key) { values.delete(String(key)); },
    clear() { values = new Map(); },
  };
}

if (!globalThis.localStorage) globalThis.localStorage = createStorage();
if (!globalThis.sessionStorage) globalThis.sessionStorage = createStorage();

afterEach(() => { cleanup(); localStorage.clear(); sessionStorage.clear(); });
