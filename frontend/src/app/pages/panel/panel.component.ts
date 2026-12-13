import { Component, OnDestroy, OnInit, inject, signal } from '@angular/core';
import { DatePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Subscription, forkJoin, interval, startWith, switchMap } from 'rxjs';
import { ApiService } from '../../core/api.service';
import { CLASE_SEMAFORO, ayer, mensajeError, mmss, pct } from '../../core/formato';
import {
  Alerta, Estacion, EventoBitacora, FilaBolsas, HoldingItem, Indicadores, MarcaRevisar, MermaRegistro, OrdenResumen,
  Recomendaciones,
} from '../../core/modelos';

function hoy(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

/**
 * Panel del encargado (Tabla 9 del Informe 1): alertas (RF-11), recomendación de dotación con su respaldo (RF-10),
 * dotación por estación, órdenes con sus tiempos y entrega (RF-05, RF-07), holding y mermas (RF-04),
 * corrección de marcas y marcas por revisar (RF-06).
 */
@Component({
  selector: 'app-panel',
  standalone: true,
  imports: [DatePipe, FormsModule],
  templateUrl: './panel.component.html',
  styleUrl: './panel.component.css',
})
export class PanelComponent implements OnInit, OnDestroy {
  private api = inject(ApiService);
  ordenes = signal<OrdenResumen[]>([]);
  alertas = signal<Alerta[]>([]);
  estaciones = signal<Estacion[]>([]);
  holding = signal<HoldingItem[]>([]);
  mermas = signal<MermaRegistro[]>([]);
  revisar = signal<EventoBitacora[]>([]);
  ind = signal<Indicadores | null>(null);
  marcas = signal<MarcaRevisar[]>([]);
  inventario = signal<FilaBolsas[]>([]);
  entregadas: Record<number, number | null> = {};
  pct = pct;
  clase(s: string): string { return CLASE_SEMAFORO[s] ?? 'text-bg-secondary'; }
  rec = signal<Recomendaciones | null>(null);
  mensaje = signal('');
  mmss = mmss;
  hoy = hoy;
  ayer = ayer;
  fecha = hoy();
  origen = '';
  dotaciones: Record<number, number | undefined> = {};
  lote: number | null = null;
  campo: 'hora_inicio' | 'hora_fin' = 'hora_fin';
  hora = '';
  motivo = '';
  private subs: Subscription[] = [];

  ngOnInit(): void {
    this.subs.push(
      interval(2000).pipe(startWith(0), switchMap(() => forkJoin({
        ordenes: this.api.ordenes(), alertas: this.api.alertas(),
        holding: this.api.lista<HoldingItem>('holding', { vigente: 1 }),
      }))).subscribe({
        next: (r) => { this.ordenes.set(r.ordenes); this.alertas.set(r.alertas.alertas); this.holding.set(r.holding); },
      }),
      interval(5000).pipe(startWith(0), switchMap(() => forkJoin({
        ind: this.api.indicadores(hoy()), marcas: this.api.marcasRevisar(),
      }))).subscribe({ next: (r) => { this.ind.set(r.ind); this.marcas.set(r.marcas.marcas); } }),
      interval(10000).pipe(startWith(0), switchMap(() => forkJoin({
        mermas: this.api.lista<MermaRegistro>('mermas'),
        estaciones: this.api.lista<Estacion>('estaciones'),
        bitacora: this.api.lista<any>('bitacora', { tipo: 'CORRECCION,DOTACION' }),
      }))).subscribe({
        next: (r) => {
          this.mermas.set(r.mermas.slice(0, 15));
          this.estaciones.set(r.estaciones.filter((e) => e.activo));
          const eventos: EventoBitacora[] = Array.isArray(r.bitacora) ? r.bitacora : (r.bitacora as any).results ?? [];
          this.revisar.set(eventos.slice(0, 20));
        },
      }),
    );
    this.cargarRecomendaciones();
    this.cargarInventario();
  }

  cargarInventario(): void {
    this.api.bolsasTandas().subscribe({ next: (r) => this.inventario.set(r.filas), error: (e) => this.mensaje.set(mensajeError(e)) });
  }

  franjaActual(): string {
    const h = String(new Date().getHours()).padStart(2, '0');
    return `${h}:00-${h}:59`;
  }

  guardarEntregado(f: FilaBolsas): void {
    const v = this.entregadas[f.proyeccion];
    if (v === undefined || v === null || String(v) === '') { this.mensaje.set('Ingrese la cantidad de bolsas entregadas'); return; }
    this.api.inventarioEntregado(f.proyeccion, Number(v)).subscribe({
      next: () => { this.mensaje.set(`Inventario entregado de ${f.insumo} ${f.franja}: ${v} bolsa(s)`); this.cargarInventario(); },
      error: (e) => this.mensaje.set(mensajeError(e)),
    });
  }

  revisarMarca(m: MarcaRevisar): void {
    this.lote = m.lote;
    this.campo = m.campo_sugerido;
    this.hora = '';
    this.motivo = m.tipo === 'ABIERTA' ? 'Operario no presionó el botón al terminar' : 'Pulsación doble: se reabre el lote';
    this.mensaje.set(m.tipo === 'ABIERTA'
      ? `Lote ${m.lote}: ingrese la hora real de término y guarde la corrección`
      : `Lote ${m.lote}: guarde sin hora para reabrirlo (vuelve a quedar en curso)`);
  }

  ngOnDestroy(): void { this.subs.forEach((s) => s.unsubscribe()); }

  usarFecha(f: string): void { this.fecha = f; this.cargarRecomendaciones(); }

  cargarRecomendaciones(): void {
    if (!this.fecha) return;
    this.api.recomendaciones(this.fecha, this.origen).subscribe({
      next: (r) => this.rec.set(r), error: (e) => this.mensaje.set(mensajeError(e)),
    });
  }

  guardarResumen(): void {
    this.api.guardarResumen(this.fecha, this.origen).subscribe({
      next: (r) => this.mensaje.set(`Resumen estadístico guardado (${r.length} estación/franja) con órdenes: ${this.origen || 'todas'}`),
      error: (e) => this.mensaje.set(mensajeError(e)),
    });
  }

  guardarDotacion(e: Estacion): void {
    const valor = Number(this.dotaciones[e.id] ?? e.capacidad_personal);
    this.api.dotacion(e.id, valor).subscribe({
      next: () => {
        this.mensaje.set(`Dotación de ${e.nombre} registrada: ${valor} persona(s)`);
        delete this.dotaciones[e.id];
        this.api.lista<Estacion>('estaciones').subscribe((l) => this.estaciones.set(l.filter((x) => x.activo)));
        this.cargarRecomendaciones();
      },
      error: (err) => this.mensaje.set(mensajeError(err)),
    });
  }

  procesarMermas(): void {
    this.api.procesarMermas().subscribe({
      next: (r) => {
        this.mensaje.set(`Mermas procesadas: ${r.unidades_en_merma} porción(es) vencida(s)`);
        this.api.lista<MermaRegistro>('mermas').subscribe((m) => this.mermas.set(m.slice(0, 15)));
      },
      error: (e) => this.mensaje.set(mensajeError(e)),
    });
  }

  elegirLote(id: number): void { this.lote = id; this.mensaje.set(`Lote ${id} seleccionado para corregir`); }

  corregir(): void {
    if (!this.lote) return;
    const nueva = this.hora ? new Date(this.hora).toISOString() : null;
    this.api.corregir(this.lote, this.campo, nueva, this.motivo).subscribe({
      next: () => {
        this.mensaje.set('Corrección registrada en la bitácora'); this.motivo = ''; this.hora = '';
        this.api.marcasRevisar().subscribe((r) => this.marcas.set(r.marcas));
        this.api.lista<EventoBitacora>('bitacora', { tipo: 'CORRECCION,DOTACION' }).subscribe((l) => this.revisar.set(l.slice(0, 20)));
      },
      error: (e) => this.mensaje.set(mensajeError(e, 'No se pudo corregir')),
    });
  }
}
