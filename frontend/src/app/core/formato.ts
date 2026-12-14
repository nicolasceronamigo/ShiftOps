/** Segundos → mm:ss (o h:mm:ss). */
export function mmss(seg: number | null | undefined): string {
  if (seg === null || seg === undefined) return '—';
  const s = Math.max(0, Math.round(seg));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  const dd = (n: number) => n.toString().padStart(2, '0');
  return h ? `${h}:${dd(m)}:${dd(r)}` : `${dd(m)}:${dd(r)}`;
}

export function porcentaje(transcurrido: number | null, esperado: number | null): string {
  if (!transcurrido || !esperado) return '';
  return `${Math.round((transcurrido / esperado) * 100)} %`;
}

/** Mensaje de error legible a partir de una respuesta de la API (DRF devuelve {detail} o {campo: [..]}). */
export function mensajeError(e: any, porDefecto = 'No se pudo completar la operación'): string {
  if (!e) return porDefecto;
  if (e.status === 0) return 'No hay conexión con el servidor';
  if (e.status === 403) return 'Su rol no tiene permiso para esta operación';
  if (e.status === 409) return e.error?.detail ?? 'El registro está en uso y no puede eliminarse';
  const d = e.error;
  if (typeof d === 'string') return porDefecto;
  if (d?.detail) return String(d.detail);
  if (d && typeof d === 'object') {
    const partes = Object.entries(d).map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(' ') : String(v)}`);
    if (partes.length) return partes.join(' · ');
  }
  return porDefecto;
}

/** Fecha de ayer en formato AAAA-MM-DD (hora local), por defecto de los reportes. */
export function ayer(): string {
  const d = new Date(Date.now() - 86400000);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

export function pct(v: number | null | undefined): string {
  return v === null || v === undefined ? '—' : `${v > 0 ? '+' : ''}${v} %`;
}

export const CLASE_SEMAFORO: Record<string, string> = {
  VERDE: 'text-bg-success', AMARILLO: 'text-bg-warning', ROJO: 'text-bg-danger', GRIS: 'text-bg-secondary',
};
