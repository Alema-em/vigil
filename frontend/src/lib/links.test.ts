import { describe, expect, it } from "vitest";
import { layoutLinkedAccounts } from "./links";

describe("layoutLinkedAccounts", () => {
  it("places accounts on a ring and devices nearer the centre", () => {
    const layout = layoutLinkedAccounts(["acc_b", "acc_a", "acc_c"], ["dev_2", "dev_1"]);
    const accounts = layout.nodes.filter((node) => node.kind === "account");
    const devices = layout.nodes.filter((node) => node.kind === "device");
    expect(accounts.map((node) => node.id)).toEqual(["acc_a", "acc_b", "acc_c"]);
    expect(devices.map((node) => node.id)).toEqual(["dev_1", "dev_2"]);
    const cx = layout.width / 2;
    const cy = layout.height / 2;
    const accountRadii = accounts.map((node) => Math.hypot(node.x - cx, node.y - cy));
    const deviceRadii = devices.map((node) => Math.hypot(node.x - cx, node.y - cy));
    expect(Math.max(...deviceRadii)).toBeLessThan(Math.min(...accountRadii));
    expect(accountRadii[0]).toBeCloseTo(accountRadii[1] ?? 0, 5);
  });

  it("keeps a single device at the centre", () => {
    const layout = layoutLinkedAccounts(["acc_a", "acc_b"], ["dev_1"]);
    const device = layout.nodes.find((node) => node.kind === "device");
    expect(device?.x).toBeCloseTo(layout.width / 2, 5);
    expect(device?.y).toBeCloseTo(layout.height / 2, 5);
  });

  it("returns no nodes for empty input", () => {
    expect(layoutLinkedAccounts([], []).nodes).toEqual([]);
  });
});
