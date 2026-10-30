import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

afterEach(() => {
  cleanup();             // unmount what the test rendered (automatic only with vitest globals)
  vi.unstubAllGlobals(); // e.g. a stubbed fetch
});
