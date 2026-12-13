import { Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ApiService } from '../../core/api.service';
import { mensajeError, mmss } from '../../core/formato';
import {
  FilaBolsas, Insumo, PasoEsperado, ProcesoEsperado, ResultadoImportacion, TiempoEsperado,
} from '../../core/modelos';

type Franja = 'PUNTA' | 'VALLE';
const FUENTES = [
  { v: 'LEVANTAMIENTO', t: 'Levantamiento en terreno' },
  { v: 'FICHA_TECNICA', t: 'Ficha técnica' },
  { v: 'ESTIMACION', t: 'Estimación' },
];

/**
 * Vista 1 · Proceso esperado (Administrador): tiempos esperados por tarea y franja con su fuente (RF-14), insumos,
 * importación de la proyección por franja (RF-16), bolsas y tandas necesarias (RF-17) e inventario entregado (RF-18).
 */
@Component({
  selector: 'app-vista1',
  standalone: true,
  imports: [FormsModule],
  templateUrl: './vista1.component.html',
  styleUrl: './vista1.component.css',
})
export class Vista1Component implements OnInit {
  private api = inject(ApiService);
  procesos = signal<ProcesoEsperado[]>([]);
  insumos = signal<Insumo[]>([]);
  filas = signal<FilaBolsas[]>([]);
  resultado = signal<ResultadoImportacion | null>(null);
  mensaje = signal('');
  esError = signal(false);
  fuentes = FUENTES;
  mmss = mmss;
  archivo: File | null = null;
  incrementoPct = 10;
  entregados: Record<number, number | null> = {};
  ins: Partial<Insumo> & { tarea_item: number | null } = this.insumoVacio();

  ngOnInit(): void {
    this.cargarProcesos();
    this.cargarInsumos();
    this.api.ajustes().subscribe({
      next: (a) => { this.incrementoPct = Math.round(a.valores['incremento'] * 100); this.calcular(); },
      error: (e) => this.aviso(mensajeError(e), true),
    });
  }

  private aviso(texto: string, error = false): void { this.mensaje.set(texto); this.esError.set(error); }

  private insumoVacio() {
    return { codigo: '', nombre: '', unidad_inventario: 'bolsa', unidades_por_bolsa: 25, bolsas_por_parada: 2,
             caducidad_minutos: 7, tarea_item: null as number | null };
  }

  // ---- tiempos esperados
  cargarProcesos(): void {
    this.api.procesoEsperado().subscribe({ next: (p) => this.procesos.set(p), error: (e) => this.aviso(mensajeError(e), true) });
  }

  private actual(s: PasoEsperado, f: Franja) { return f === 'PUNTA' ? s.punta : s.valle; }

  guardarTiempo(s: PasoEsperado, franja: Franja, ev: Event): void {
    const valor = Number((ev.target as HTMLInputElement).value);
    const previo = this.actual(s, franja);
    const peticion = previo
      ? this.api.actualizar<TiempoEsperado>('tiempos-esperados', previo.id, { duracion_esperada: valor })
      : this.api.crear<TiempoEsperado>('tiempos-esperados', { tarea_item: s.tarea_item, franja_horaria: franja,
                                                               duracion_esperada: valor, fuente: 'ESTIMACION' });
    peticion.subscribe({
      next: () => { this.aviso(`Tiempo de «${s.tarea}» (${franja.toLowerCase()}) guardado`); this.cargarProcesos(); },
      error: (e) => { this.aviso(mensajeError(e), true); this.cargarProcesos(); },
    });
  }

  guardarFuente(s: PasoEsperado, franja: Franja, fuente: string): void {
    const previo = this.actual(s, franja);
    if (!previo || previo.fuente === fuente) return;
    this.api.actualizar('tiempos-esperados', previo.id, { fuente }).subscribe({
      next: () => { this.aviso(`Fuente de «${s.tarea}» (${franja.toLowerCase()}) actualizada`); this.cargarProcesos(); },
      error: (e) => { this.aviso(mensajeError(e), true); this.cargarProcesos(); },
    });
  }

  // ---- insumos
  cargarInsumos(): void {
    this.api.lista<Insumo>('insumos').subscribe({ next: (l) => this.insumos.set(l), error: (e) => this.aviso(mensajeError(e), true) });
  }

  opcionesTarea(): { id: number; nombre: string }[] {
    return this.procesos().flatMap((p) => p.pasos.map((s) => ({ id: s.tarea_item, nombre: `${p.nombre} · ${s.tarea}` })));
  }

  editar(i: Insumo): void { this.ins = { ...i }; }
  limpiarInsumo(): void { this.ins = this.insumoVacio(); }

  guardarInsumo(): void {
    const { id, tarea_item_nombre, ...cuerpo } = this.ins as Insumo;
    const peticion = id ? this.api.actualizar('insumos', id, cuerpo) : this.api.crear('insumos', cuerpo);
    peticion.subscribe({
      next: () => { this.aviso('Insumo guardado'); this.limpiarInsumo(); this.cargarInsumos(); this.calcular(); },
      error: (e) => this.aviso(mensajeError(e), true),
    });
  }

  eliminarInsumo(i: Insumo): void {
    this.api.eliminar('insumos', i.id).subscribe({
      next: () => { this.aviso(`Insumo ${i.codigo} eliminado`); this.cargarInsumos(); this.calcular(); },
      error: (e) => this.aviso(mensajeError(e), true),
    });
  }

  // ---- proyección
  elegirArchivo(ev: Event): void { this.archivo = (ev.target as HTMLInputElement).files?.[0] ?? null; }

  importar(): void {
    if (!this.archivo) return;
    this.api.importarProyeccion(this.archivo).subscribe({
      next: (r) => { this.resultado.set(r); this.aviso('Importación finalizada'); this.calcular(); },
      error: (e) => { this.resultado.set(null); this.aviso(mensajeError(e, 'No se pudo importar el archivo'), true); },
    });
  }

  calcular(): void {
    const inc = Number(this.incrementoPct) / 100;
    if (isNaN(inc) || inc < 0 || inc > 1) { this.aviso('El incremento debe estar entre 0 % y 100 %', true); return; }
    this.api.bolsasTandas(inc).subscribe({
      next: (r) => this.filas.set(r.filas), error: (e) => this.aviso(mensajeError(e), true),
    });
  }

  guardarIncremento(): void {
    const inc = Number(this.incrementoPct) / 100;
    this.api.guardarAjustes({ incremento: inc }).subscribe({
      next: () => this.aviso(`Incremento por defecto: ${this.incrementoPct} %`),
      error: (e) => this.aviso(mensajeError(e), true),
    });
  }

  guardarEntregado(f: FilaBolsas): void {
    const v = this.entregados[f.proyeccion];
    if (v === undefined || v === null) { this.aviso('Ingrese la cantidad entregada', true); return; }
    this.api.inventarioEntregado(f.proyeccion, Number(v)).subscribe({
      next: () => { this.aviso(`Inventario entregado de ${f.insumo} ${f.franja}: ${v}`); this.calcular(); },
      error: (e) => this.aviso(mensajeError(e), true),
    });
  }
}
