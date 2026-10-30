import { describe, expect, it } from "vitest";
import { fetchRows } from "./pagedRows";

const rows = Array.from({ length: 1234 }, (_, i) => i);
const pages: Array<[number, number]> = [];
const fetchPage = async (limit: number, offset: number) => {
  pages.push([limit, offset]);
  return rows.slice(offset, offset + limit);
};

describe("fetchRows", () => {
  it("fetches one more row than shown, to know whether there are more", async () => {
    pages.length = 0;
    expect((await fetchRows(fetchPage, 20)).length).toBe(21);
    expect(pages).toEqual([[21, 0]]);
  });

  it("loads all of them in pages the API allows", async () => {
    pages.length = 0;
    expect((await fetchRows(fetchPage, Infinity)).length).toBe(1234);
    expect(pages).toEqual([[500, 0], [500, 500], [500, 1000]]);
  });

  it("stops at a short page", async () => {
    pages.length = 0;
    const few = async (limit: number, offset: number) => [1, 2, 3].slice(offset, offset + limit);
    expect(await fetchRows(few, 40)).toEqual([1, 2, 3]);
  });
});
