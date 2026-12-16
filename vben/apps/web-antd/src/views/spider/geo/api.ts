import { requestClient } from '#/api/request';
export interface Origin { name: string; latitude: number; longitude: number }
export interface Traffic {
  origin: Origin; total: number; failed: number; mapped: number; unmapped: number;
  minutes: number; from: string; to: string; truncated: boolean; geoip_ready: boolean; coverage: string;
  points: { ip: string; name: string; country: string; latitude: number; longitude: number; count: number }[];
}
export const geoApi = {
  origin: () => requestClient.get<Origin>('/v1/geo/origin'),
  saveOrigin: (origin: Origin) => requestClient.put<Origin>('/v1/geo/origin', origin),
  traffic: (minutes: number) => requestClient.get<Traffic>('/v1/geo/traffic', { params: { minutes } }),
};
