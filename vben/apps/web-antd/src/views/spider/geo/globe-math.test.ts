import { describe, expect, it } from 'vitest';
import { globePoint, arcPoints } from './globe-math';

describe('globe coordinates and request arcs', () => {
  it('places poles and equator on a unit sphere', () => {
    expect(globePoint(90, 0).y).toBeCloseTo(1);
    expect(globePoint(0, 0).x).toBeCloseTo(1);
    expect(globePoint(0, 90).z).toBeCloseTo(-1);
    expect(globePoint(39.904167, 116.4075).length()).toBeCloseTo(1);
  });
  it('keeps flight arcs above the surface with correct endpoints', () => {
    const a = globePoint(39.9, 116.4); const b = globePoint(40.7, -74);
    const points = arcPoints(a, b);
    expect(points[0]!.clone().normalize().distanceTo(a)).toBeLessThan(1e-6);
    expect(points.at(-1)!.clone().normalize().distanceTo(b)).toBeLessThan(1e-6);
    expect(points.every(p => p.length() >= 1.014)).toBe(true);
  });
  it('handles coincident and antipodal destinations without NaN', () => {
    for (const end of [globePoint(0, 0), globePoint(0, 180)]) {
      const points = arcPoints(globePoint(0, 0), end);
      expect(points.every(p => p.toArray().every(Number.isFinite))).toBe(true);
      expect(points.at(-1)!.clone().normalize().distanceTo(end)).toBeLessThan(1e-6);
    }
  });
});
