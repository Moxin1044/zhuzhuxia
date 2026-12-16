import { Vector3 } from 'three';

export function globePoint(latitude: number, longitude: number, radius = 1) {
  const lat = latitude * Math.PI / 180;
  const lon = longitude * Math.PI / 180;
  return new Vector3(radius * Math.cos(lat) * Math.cos(lon), radius * Math.sin(lat),
    -radius * Math.cos(lat) * Math.sin(lon));
}

export function arcPoints(a: Vector3, b: Vector3, steps = 80) {
  const start = a.clone().normalize();
  const end = b.clone().normalize();
  const angle = Math.acos(Math.max(-1, Math.min(1, start.dot(end))));
  let axis = new Vector3().crossVectors(start, end);
  if (axis.lengthSq() < 1e-10) {
    axis = new Vector3().crossVectors(start, Math.abs(start.y) < 0.9 ? new Vector3(0, 1, 0) : new Vector3(1, 0, 0));
  }
  axis.normalize();
  return Array.from({ length: steps + 1 }, (_, i) => {
    const t = i / steps;
    return start.clone().applyAxisAngle(axis, angle * t)
      .multiplyScalar(1.015 + Math.sin(Math.PI * t) * (0.08 + angle * 0.18));
  });
}
