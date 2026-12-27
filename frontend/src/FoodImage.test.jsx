import { readdirSync, readFileSync, statSync } from "node:fs";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";
import FoodImage, { baseName, FoodStack, photoOf, typicalDish } from "./FoodImage.jsx";
import photos from "./photos.json";

const ALL = { "Masala Dosa": { file: "masala-dosa.webp" }, "Idli Sambar": { file: "idli-sambar.webp" }, "Medu Vada": { file: "medu-vada.webp" } };
const read = (path) => JSON.parse(readFileSync(`../data/${path}`, "utf-8"));
afterEach(cleanup);

test("sizes of one dish share a photo; different dishes never do", () => {
  for (const name of ["Masala Dosa", "Masala Dosa (Large)", "Masala Dosa (Regular)", "Masala Dosa (Combo)", "Masala Dosa (Special)"]) {
    expect(photoOf(name, ALL).file).toBe("masala-dosa.webp");
  }
  expect(baseName("Veg Thali (Coastal) (Large)")).toBe("Veg Thali");
  expect(photoOf("Mysore Masala Dosa", ALL)).toBeNull(); // similar name, other dish: no guessing
  expect(photoOf("constructor", ALL)).toBeNull();
});

test("a dish without an accurate photo gets the same plain plate every time", () => {
  render(<><FoodImage name="Unknown Dish (Large)" size={84} all={ALL} /><FoodImage name={null} size={84} all={ALL} /></>);
  const plates = screen.getAllByRole("img");
  expect(plates.map((p) => p.tagName)).toEqual(["svg", "svg"]);
  expect(plates[0].getAttribute("aria-label")).toBe("No photo of Unknown Dish");
});

test("photos are lazy, have a fixed size and useful alt text", () => {
  render(<FoodImage name="Masala Dosa (Large)" size={84} all={ALL} />);
  const image = screen.getByAltText("Masala Dosa (example photo)");
  expect(image.getAttribute("loading")).toBe("lazy");
  expect([image.getAttribute("width"), image.getAttribute("height")]).toEqual(["84", "84"]);
});

test("a drawing is never presented as a photo", () => {
  render(<FoodImage name="Soup" size={40} all={{ Soup: { file: "soup.webp", illustration: true } }} />);
  expect(screen.getByAltText("Soup (illustration)")).toBeTruthy();
});

test("every dish on the menu has a picture", () => {
  const missing = [...new Set(read("dishes.json").map((d) => d.name))].filter((name) => !photoOf(name));
  expect(missing).toEqual([]);
});

test("a restaurant always shows the same typical dish of its own cuisine", () => {
  expect(typicalDish("South Indian", "R001", ALL)).toBe(typicalDish("South Indian", "R001", ALL));
  expect(typicalDish("South Indian", "R002", ALL)).not.toBe(typicalDish("South Indian", "R001", ALL));
  expect(typicalDish("Chinese", "R003", ALL)).toBeNull(); // no Chinese photo here: a plate, not a dosa
  expect(typicalDish("New Cuisine", "R004", ALL)).toBeNull();
});

test("an order shows each dish once, and at most three", () => {
  const items = ["Masala Dosa", "Masala Dosa (Large)", "Idli Sambar", "Medu Vada", "Other"].map((name) => ({ name }));
  render(<FoodStack items={items} size={40} />);
  expect(screen.getAllByRole("img")).toHaveLength(3);
  expect(screen.getByText("+1")).toBeTruthy();
});

test("every photo belongs to a real dish, exists, is small, and is credited", () => {
  const dishes = new Set(read("dishes.json").map((d) => baseName(d.name)));
  expect(dishes.size).toBe(46);
  const folder = "public/food"; // tests run from the frontend folder
  for (const [dish, photo] of Object.entries(photos)) {
    expect(dishes.has(dish), dish).toBe(true);
    expect(statSync(`${folder}/${photo.file}`).size, dish).toBeLessThan(30_000);
    if (photo.illustration) continue; // our own drawing: nobody to credit
    expect(photo.author && photo.source.startsWith("https://commons.wikimedia.org/"), dish).toBeTruthy();
    expect(photo.license, dish).toMatch(/^(CC0|Public domain|CC BY(-SA)? \d)/);
  }
  const files = Object.values(photos).map((p) => p.file);
  expect(new Set(files).size).toBe(files.length); // no photo is used for two dishes
  expect(readdirSync(folder).filter((f) => f.endsWith(".webp")).sort()).toEqual(files.sort());
});
