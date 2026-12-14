export type Semaforo = 'VERDE' | 'AMARILLO' | 'ROJO' | 'GRIS';

export interface Lote {
  id: number;
  tarea: string;
  item: string;
  cantidad: number;
  orden: number;
  estado: 'BLOQUEADA' | 'EN_COLA' | 'EN_CURSO' | 'TERMINADA';
  hora_inicio_espera: string | null;
  hora_inicio: string | null;
  espera: number | null;
  transcurrido: number | null;
  esperado: number | null;
  semaforo: Semaforo;
  alerta_cola?: boolean;
}

export interface EstacionTablero {
  id: number;
  nombre: string;
  teclas: string[];
  capacidad_personal: number;
  umbral_alerta_tiempo: number;
  en_curso: Lote | null;
  proxima_accion: 'INICIAR' | 'TERMINAR' | 'SIN TAREA';
  cola: Lote[];
  tandas?: TandaPlanificada[];
  bloqueados: Lote[];
}

export interface TandaPlanificada {
  insumo: number; codigo: string; nombre: string; item: string; estacion: number; franja: string;
  /** planificadas = plan de la franja; iniciadas = terminadas + en curso; producidas = solo terminadas (RF-17);
   *  pendientes = por iniciar. */
  porciones: number; planificadas: number; iniciadas: number; producidas: number; en_curso: number; pendientes: number;
  segundos_por_porcion_esperado: number | null;
}

export interface HoldingItem {
  id: number; item: string; cantidad: number; hora_almacenado: string; hora_merma: string;
  segundos_restantes: number; estacion: number | null;
}

export interface Tablero {
  hora_servidor: string;
  estaciones: EstacionTablero[];
  holding?: HoldingItem[];
}

export interface OrdenResumen {
  id: number;
  hora_llegada: string;
  hora_inicio_cola: string | null;
  hora_entrega: string | null;
  origen?: string;
  lista_para_entrega?: boolean;
  items: { item: string; cantidad: number }[];
  lotes: { id: number; tarea: string; estacion: string; cantidad: number; estado: string;
           hora_inicio_espera?: string | null; hora_inicio?: string | null; hora_fin?: string | null }[];
  tiempos: { tiempo_en_cola: number | null; tiempo_operacional: number | null; tiempo_entrega: number | null };
}

export interface Sesion {
  token: string;
  nombre: string;
  rol: 'ADMINISTRADOR' | 'ENCARGADO' | 'PANTALLA' | 'POS';
}

export interface Alerta { tipo: 'ROJO' | 'COLA'; estacion: string; lote: number; orden: number; tarea: string;
  segundos: number; esperado: number; detalle: string; }

export interface Ajustes { valores: Record<string, number>; etiquetas: Record<string, string>; }

export interface Estacion { id: number; nombre: string; activo: boolean; capacidad_personal: number;
  umbral_alerta_tiempo: number; teclas: string[]; lotes_pendientes: number; }
export interface Boton { id: number; tecla_asignada: string; estacion: number; }
export interface ItemMenu { id: number; nombre: string; activo: boolean; }
export interface Tarea { id: number; nombre: string; cantidad_lote: number; activo: boolean; }
export interface TareaItem { id: number; tarea: number; item: number; }
export interface TareaEstacion { id: number; tarea: number; estacion: number; }
export interface Dependencia { id: number; tarea_item: number; tarea_predecesora: number; }
export interface Insumo { id: number; codigo: string; nombre: string; unidad_inventario: string;
  unidades_por_bolsa: number; bolsas_por_parada: number; caducidad_minutos: number; tarea_item: number | null;
  tarea_item_nombre?: string; }
export interface Proyeccion { id: number; insumo: number; insumo_codigo: string; franja_horaria: string;
  insumo_proyectado: number; inventario_entregado: number | null; }
export interface TiempoEsperado { id: number; tarea_item: number; franja_horaria: 'PUNTA' | 'VALLE';
  duracion_esperada: number; fuente: 'LEVANTAMIENTO' | 'FICHA_TECNICA' | 'ESTIMACION'; }

export interface PasoEsperado { tarea_item: number; tarea: string; estacion: string; predecesoras: number[];
  punta: { id: number; duracion: number; fuente: string } | null;
  valle: { id: number; duracion: number; fuente: string } | null; }
export interface ProcesoEsperado { item: number; nombre: string; activo: boolean; total_punta: number;
  total_valle: number; pasos: PasoEsperado[]; }

export interface FilaBolsas { proyeccion: number; insumo: string; nombre: string; franja: string;
  unidades_proyectadas: number; bolsas: number; tandas: number; porciones_por_tanda: number;
  inventario_entregado: number | null; saldo_estimado: number | null;
  duracion_tanda_esperada: number | null; segundos_por_porcion_esperado: number | null; }

export interface ResultadoImportacion { cargadas: number; actualizadas: number; rechazadas: number;
  errores: { fila: number; motivo: string }[]; }

export interface FilaEstadistica { grupo: string; n: number; promedio: number; mediana: number;
  desviacion_estandar: number; percentil_90: number; minimo: number; maximo: number; }
export interface Estadisticas { medida: string; descripcion: string; por: string; unidad: string;
  filas: FilaEstadistica[]; medidas: Record<string, string>; }

export interface Acumulacion { franja_minutos: number;
  estaciones: { estacion: string; franjas: { desde: string; hasta: string; maximo: number; al_cierre: number }[] }[]; }

export interface Desviacion { absoluta: number | null; porcentual: number | null; semaforo: Semaforo; }
export interface Recomendaciones {
  umbral_utilizacion: number;
  filas: { estacion: string; estacion_id: number; franja: string; utilizacion: number; espera_promedio: number | null;
           lotes: number; dotacion: number; umbral_espera: number }[];
  recomendaciones: { estacion: string; estacion_id: number; franja: string; utilizacion: number;
                     motivos: string[]; recomendacion: string }[];
  dotacion: { estacion: string; hora: string; dotacion_anterior: number | null; dotacion_nueva: number | null;
              antes: { n: number; segundos_por_unidad: number | null };
              despues: { n: number; segundos_por_unidad: number | null }; variacion_porcentual: number | null }[];
}
export interface Comparacion {
  fecha: string; incremento: number; semaforo: { verde: number; amarillo: number };
  tiempos: {
    por_tarea: (Desviacion & { producto: string; tarea: string; estacion: string; tipo_franja: string; n: number; real: number; esperado: number })[];
    por_estacion: (Desviacion & { estacion: string; n: number; real: number; esperado: number })[];
    por_franja: (Desviacion & { tipo_franja: string; n: number; real: number; esperado: number })[];
  };
  tandas: (Desviacion & { insumo: string; nombre: string; franja: string; estado: string; planificadas: number;
                          iniciadas: number; producidas: number; porciones_por_tanda: number;
                          duracion_tanda_real: number | null; duracion_tanda_esperada: number | null;
                          segundos_por_porcion_real: number | null; segundos_por_porcion_esperado: number | null })[];
  inventario: (Desviacion & { insumo: string; nombre: string; franja: string; estado: string; entregado: number | null;
                              bolsas_esperadas: number; utilizado: number; saldo: number | null; situacion: string;
                              merma_porciones: number; merma_bolsas: number })[];
}
export interface RutaCritica {
  orden: number; franja: string; completa: boolean; producto_real?: string; producto_esperado?: string;
  real: null | { camino: { paso: number; tarea: string; estacion: string; tramo: number; espera: number; en_estacion: number }[];
                 total: number; aporte_por_estacion: Record<string, number> };
  esperada: null | { camino: { paso: number; tarea: string; estacion: string; tramo: number }[]; total: number;
                     aporte_por_estacion: Record<string, number> };
  diferencia_segundos?: number | null;
}
export interface EventoBitacora { id: number; estacion_nombre: string; tipo_evento: string; tecla: string;
  hora_servidor: string; motivo_correccion: string; actividad_tarea: number | null; usuario_nombre: string | null; }
export interface MermaRegistro { id: number; item_nombre: string; cantidad: number; hora_registro: string; }

export interface Indicadores {
  en_vivo: boolean; ordenes: number; ordenes_en_curso: number; ordenes_completas: number;
  tiempo_en_cola: { real: number | null };
  tiempo_operacional: Desviacion & { real: number | null; esperado: number | null };
  tiempo_entrega: Desviacion & { real: number | null; esperado: number | null };
  alertas_rojas: number; alertas_cola: number;
  merma: { bolsas: number; entregadas: number; porcentaje: number | null };
}
export interface MarcaRevisar { tipo: 'ABIERTA' | 'DOBLE'; lote: number; orden: number; estacion: string; tarea: string;
  cantidad: number; hora: string; problema: string; campo_sugerido: 'hora_inicio' | 'hora_fin'; }
