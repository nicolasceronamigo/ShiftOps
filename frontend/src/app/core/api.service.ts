import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { API_URL } from './api.config';
import {
  Acumulacion, Ajustes, Alerta, Comparacion, Estadisticas, FilaBolsas, Indicadores, MarcaRevisar, OrdenResumen,
  ProcesoEsperado,
  Recomendaciones, ResultadoImportacion, RutaCritica, Tablero,
} from './modelos';

type Params = Record<string, string | number | undefined | null>;

function params(p?: Params): HttpParams {
  let h = new HttpParams();
  for (const [k, v] of Object.entries(p ?? {})) if (v !== undefined && v !== null && v !== '') h = h.set(k, String(v));
  return h;
}

/**
 * Cliente de la API REST de ShiftOps. Centraliza todas las rutas que usan las pantallas; el token lo agrega el
 * interceptor. Los parámetros vacíos no se envían, así un filtro sin valor equivale a «todas».
 */
@Injectable({ providedIn: 'root' })
export class ApiService {
  private http = inject(HttpClient);

  // ---- genéricos (CRUD de los catálogos)
  lista<T>(recurso: string, p?: Params): Observable<T[]> {
    return this.http.get<T[]>(`${API_URL}/${recurso}/`, { params: params(p) });
  }
  crear<T>(recurso: string, cuerpo: object): Observable<T> {
    return this.http.post<T>(`${API_URL}/${recurso}/`, cuerpo);
  }
  actualizar<T>(recurso: string, id: number, cuerpo: object): Observable<T> {
    return this.http.patch<T>(`${API_URL}/${recurso}/${id}/`, cuerpo);
  }
  eliminar(recurso: string, id: number): Observable<unknown> {
    return this.http.delete(`${API_URL}/${recurso}/${id}/`);
  }

  // ---- operación
  tablero(): Observable<Tablero> { return this.http.get<Tablero>(`${API_URL}/tablero/`); }

  pulsar(tecla: string): Observable<{ accion: string; estacion?: string }> {
    return this.http.post<{ accion: string; estacion?: string }>(`${API_URL}/pulsaciones/`, { tecla });
  }

  /** Sin fecha: las 50 más recientes. Con fecha (AAAA-MM-DD): todas las del día; origen opcional (POS o SIMULADA). */
  ordenes(fecha?: string, origen?: string): Observable<OrdenResumen[]> {
    return this.http.get<OrdenResumen[]>(`${API_URL}/ordenes/`, { params: params({ fecha, origen }) });
  }

  marcasRevisar(): Observable<{ marcas: MarcaRevisar[] }> {
    return this.http.get<{ marcas: MarcaRevisar[] }>(`${API_URL}/marcas-revisar/`);
  }

  indicadores(fecha?: string, origen?: string): Observable<Indicadores> {
    return this.http.get<Indicadores>(`${API_URL}/reportes/indicadores/`, { params: params({ fecha, origen }) });
  }

  corregir(actividadId: number, campo: 'hora_inicio' | 'hora_fin', nuevaHora: string | null, motivo: string) {
    return this.http.post(`${API_URL}/actividades/${actividadId}/corregir/`, { campo, nueva_hora: nuevaHora, motivo });
  }

  alertas(): Observable<{ hora_servidor: string; alertas: Alerta[] }> {
    return this.http.get<{ hora_servidor: string; alertas: Alerta[] }>(`${API_URL}/alertas/`);
  }

  dotacion(estacionId: number, capacidad: number) {
    return this.http.post(`${API_URL}/estaciones/${estacionId}/dotacion/`, { capacidad_personal: capacidad });
  }

  procesarMermas(): Observable<{ unidades_en_merma: number }> {
    return this.http.post<{ unidades_en_merma: number }>(`${API_URL}/holding-procesar-mermas/`, {});
  }

  // ---- configuración
  ajustes(): Observable<Ajustes> { return this.http.get<Ajustes>(`${API_URL}/configuracion/`); }
  guardarAjustes(valores: Record<string, number>): Observable<Ajustes> {
    return this.http.put<Ajustes>(`${API_URL}/configuracion/`, valores);
  }

  // ---- Vista 1
  procesoEsperado(): Observable<ProcesoEsperado[]> {
    return this.http.get<ProcesoEsperado[]>(`${API_URL}/items/proceso-esperado/`);
  }
  bolsasTandas(incremento?: number): Observable<{ incremento: number; filas: FilaBolsas[] }> {
    return this.http.get<{ incremento: number; filas: FilaBolsas[] }>(`${API_URL}/linea-base/bolsas-tandas/`,
      { params: params({ incremento }) });
  }
  importarProyeccion(archivo: File): Observable<ResultadoImportacion> {
    const f = new FormData();
    f.append('archivo', archivo);
    return this.http.post<ResultadoImportacion>(`${API_URL}/linea-base/importar/`, f);
  }
  inventarioEntregado(proyeccionId: number, valor: number) {
    return this.http.post(`${API_URL}/proyecciones/${proyeccionId}/inventario/`, { inventario_entregado: valor });
  }

  // ---- Vista 2
  estadisticas(p: Params): Observable<Estadisticas> {
    return this.http.get<Estadisticas>(`${API_URL}/reportes/estadisticas/`, { params: params(p) });
  }
  acumulacion(fecha: string, origen?: string): Observable<Acumulacion> {
    return this.http.get<Acumulacion>(`${API_URL}/reportes/acumulacion/`, { params: params({ fecha, origen }) });
  }
  recomendaciones(fecha: string, origen?: string): Observable<Recomendaciones> {
    return this.http.get<Recomendaciones>(`${API_URL}/reportes/recomendaciones/`, { params: params({ fecha, origen }) });
  }
  guardarResumen(fecha: string, origen?: string): Observable<unknown[]> {
    return this.http.post<unknown[]>(`${API_URL}/analisis/generar-resumen/`, { origen: origen ?? '' }, { params: params({ fecha }) });
  }
  comparacion(fecha: string, origen?: string): Observable<Comparacion> {
    return this.http.get<Comparacion>(`${API_URL}/reportes/comparacion/`, { params: params({ fecha, origen }) });
  }
  rutaCritica(ordenId: number): Observable<RutaCritica> {
    return this.http.get<RutaCritica>(`${API_URL}/ordenes/${ordenId}/ruta-critica/`);
  }

  /** Descarga un CSV (el token viaja por el interceptor, por eso no se usa un enlace directo). */
  descargarCsv(ruta: string, p: Params, nombre: string): Observable<Blob> {
    const obs = this.http.get(`${API_URL}/${ruta}`, { params: params({ ...p, formato: 'csv' }), responseType: 'blob' });
    return new Observable<Blob>((sub) => {
      const s = obs.subscribe({
        next: (b) => {
          const url = URL.createObjectURL(b);
          const a = document.createElement('a');
          a.href = url; a.download = nombre; a.click();
          URL.revokeObjectURL(url);
          sub.next(b); sub.complete();
        },
        error: (e) => sub.error(e),
      });
      return () => s.unsubscribe();
    });
  }
}
