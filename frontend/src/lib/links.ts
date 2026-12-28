export interface LinkNode {
  kind: "account" | "device";
  id: string;
  x: number;
  y: number;
}

export interface LinkLayout {
  width: number;
  height: number;
  nodes: LinkNode[];
}

function placeRing(
  ids: string[],
  kind: LinkNode["kind"],
  cx: number,
  cy: number,
  radius: number,
): LinkNode[] {
  if (ids.length === 0) {
    return [];
  }
  if (ids.length === 1) {
    return [{ kind, id: ids[0], x: cx, y: cy - radius }];
  }
  return ids.map((id, index) => {
    const angle = -Math.PI / 2 + (index * 2 * Math.PI) / ids.length;
    return {
      kind,
      id,
      x: cx + radius * Math.cos(angle),
      y: cy + radius * Math.sin(angle),
    };
  });
}

export function layoutLinkedAccounts(
  accountIds: string[],
  deviceIds: string[],
  size = 168,
): LinkLayout {
  const cx = size / 2;
  const cy = size / 2;
  const accounts = [...accountIds].sort();
  const devices = [...deviceIds].sort();
  const accountRadius = devices.length > 0 ? size * 0.36 : size * 0.28;
  const deviceRadius = accounts.length > 2 ? size * 0.14 : 0;
  return {
    width: size,
    height: size,
    nodes: [
      ...placeRing(accounts, "account", cx, cy, accountRadius),
      ...placeRing(devices, "device", cx, cy, deviceRadius),
    ],
  };
}
