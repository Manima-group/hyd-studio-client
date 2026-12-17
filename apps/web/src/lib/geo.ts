/**
 * One-shot location for attendance taps. Never tracks continuously: the browser is asked once per tap, and a
 * denied or unavailable permission is sent as such so the server records an exception instead of guessing.
 */
export type Reading = {
  permission: "granted" | "denied" | "unavailable";
  latitude: number | null;
  longitude: number | null;
  accuracy_m: number | null;
  captured_at: string;
};

export function readLocation(timeoutMs = 15000): Promise<Reading> {
  const now = () => new Date().toISOString();
  if (typeof navigator === "undefined" || !("geolocation" in navigator)) {
    return Promise.resolve({ permission: "unavailable", latitude: null, longitude: null, accuracy_m: null, captured_at: now() });
  }
  return new Promise((resolve) => {
    navigator.geolocation.getCurrentPosition(
      (pos) => resolve({
        permission: "granted", latitude: pos.coords.latitude, longitude: pos.coords.longitude,
        accuracy_m: pos.coords.accuracy, captured_at: new Date(pos.timestamp).toISOString(),
      }),
      (err) => resolve({
        permission: err.code === err.PERMISSION_DENIED ? "denied" : "unavailable",
        latitude: null, longitude: null, accuracy_m: null, captured_at: now(),
      }),
      { enableHighAccuracy: true, timeout: timeoutMs, maximumAge: 0 },
    );
  });
}
