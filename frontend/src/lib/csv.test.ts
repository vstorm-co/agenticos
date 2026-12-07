import { describe, expect, it } from "vitest";

import { parseCsv } from "./csv";

describe("parseCsv", () => {
  it("reads rows and cells, dropping a byte-order mark and the final line break", () => {
    expect(parseCsv("﻿Name,Seats\r\nAcme,3\r\n")).toEqual([
      ["Name", "Seats"],
      ["Acme", "3"],
    ]);
  });

  it("keeps a quoted cell's delimiter, line break and doubled quote", () => {
    expect(parseCsv('a,b\n"one, two","say ""hi""\nthere"\n')).toEqual([
      ["a", "b"],
      ["one, two", 'say "hi"\nthere'],
    ]);
  });

  it("splits on semicolons when the header holds more of them", () => {
    expect(parseCsv("Name;Total\nAcme;10,5")).toEqual([
      ["Name", "Total"],
      ["Acme", "10,5"],
    ]);
  });

  it("chooses the delimiter from the first record, not a quoted line break", () => {
    expect(parseCsv('"name;with;semicolons\nand a break",age\nAda,30\n')).toEqual([
      ["name;with;semicolons\nand a break", "age"],
      ["Ada", "30"],
    ]);
  });

  it("reads a quote inside an unquoted header as text when choosing the delimiter", () => {
    expect(parseCsv('x"y;Age;Team\n1;30;Red\n')).toEqual([
      ['x"y', "Age", "Team"],
      ["1", "30", "Red"],
    ]);
  });

  it("starts a quoted cell on a quote that follows a separator", () => {
    expect(parseCsv('Name;"x,y,z";Team\nAda;"1,5";Red\n')).toEqual([
      ["Name", "x,y,z", "Team"],
      ["Ada", "1,5", "Red"],
    ]);
  });

  it("keeps an escaped quote in a quoted header from exposing later semicolons", () => {
    expect(parseCsv('"a"";b;c",d\nAda,30\n')).toEqual([
      ['a";b;c', "d"],
      ["Ada", "30"],
    ]);
  });

  it("keeps an empty last cell and reads a quote inside a cell as text", () => {
    expect(parseCsv('a,b\n1,\n2,x"y')).toEqual([
      ["a", "b"],
      ["1", ""],
      ["2", 'x"y'],
    ]);
  });

  it("reads nothing from an empty file", () => {
    expect(parseCsv("")).toEqual([]);
  });
});
