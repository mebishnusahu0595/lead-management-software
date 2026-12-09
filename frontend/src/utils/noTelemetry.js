export const telemetryPlugin = {
  install() {},
}

export function useTelemetry() {
  return {
    capture: () => {},
    disable: () => {},
  }
}
