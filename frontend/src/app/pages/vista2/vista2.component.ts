import { Component, OnInit, inject, signal } from '@angular/core';
import { DatePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ApiService } from '../../core/api.service';
import { CLASE_SEMAFORO, ayer, mensajeError, mmss, pct } from '../../core/formato';
import { Acumulacion, Comparacion, Estadisticas, Indicadores, OrdenResumen, RutaCritica } from '../../core/modelos';

type Pestana = 'estadisticas' | 'acumulacion' | 'ruta' | 'comparacion';

const MEDIDAS: Record<string, string> = {
  en_estacion: 'Tiempo en estación', espera_cola: 'Espera en cola (primeras tareas)',
  espera_secuencial: 'Espera secuencial (tareas con predecesoras)', orden_cola: 'Orden · tiempo en cola',
  orden_operacional: 'Orden · tiempo operacional', orden_entrega: 'Orden · tiempo de entrega',
};
const DIMENSIONES: Record<string, string> = {
  estacion: 'Estación', tarea: 'Tarea', producto: 'Producto', franja: 'Franja horaria', tipo_franja: 'Punta / valle',
};

/**
 * Vista 2 · Proceso real y comparación (Administrador y Encargado): estadísticas (RF-12), acumulación en cola (RF-08),
 * ruta crítica real frente a la esperada (RF-09), y comparación real/esperado con semáforo (RF-15, RF-18).
 * Los reportes se pueden exportar a CSV y no contienen datos de trabajadores.
 */
@Component({
  selector: 'app-vista2',
  standalone: true,
  imports: [FormsModule, DatePipe],
  templateUrl: './vista2.component.html',
  styleUrl: './vista2.component.css',
})
export class Vista2Component implements OnInit {
  private api = inject(ApiService);
  pestanas: { id: Pestana; titulo: string }[] = [
    { id: 'estadisticas', titulo: 'Estadísticas' }, { id: 'acumulacion', titulo: 'Acumulación en cola' },
    { id: 'ruta', titulo: 'Ruta crítica' }, { id: 'comparacion', titulo: 'Real vs. esperado' },
  ];
  pestana = signal<Pestana>('estadisticas');
  fecha = ayer();
  origen = '';
  medida = 'en_estacion';
  por = 'estacion';
  medidasLista = Object.entries(MEDIDAS);
  dimensiones = DIMENSIONES;
  mmss = mmss;
  pct = pct;
  est = signal<Estadisticas | null>(null);
  acum = signal<Acumulacion | null>(null);
  cmp = signal<Comparacion | null>(null);
  ordenes = signal<OrdenResumen[]>([]);
  ruta = signal<RutaCritica | null>(null);
  ordenSel = signal<number | null>(null);
  mensaje = signal('');
  ind = signal<Indicadores | null>(null);

  ngOnInit(): void { this.recargar(); }

  ir(p: Pestana): void { this.pestana.set(p); this.recargar(); }

  recargar(): void {
    this.mensaje.set('');
    if (!this.fecha) return;
    this.api.indicadores(this.fecha, this.origen).subscribe({ next: (i) => this.ind.set(i), error: () => this.ind.set(null) });
    switch (this.pestana()) {
      case 'estadisticas': this.cargarEstadisticas(); break;
      case 'acumulacion':
        this.api.acumulacion(this.fecha, this.origen).subscribe({ next: (a) => this.acum.set(a), error: (e) => this.mensaje.set(mensajeError(e)) });
        break;
      case 'ruta':
        this.ruta.set(null); this.ordenSel.set(null);
        this.api.ordenes(this.fecha, this.origen).subscribe({
          next: (l) => this.ordenes.set(l),
          error: (e) => this.mensaje.set(mensajeError(e)),
        });
        break;
      case 'comparacion':
        this.api.comparacion(this.fecha, this.origen).subscribe({ next: (c) => this.cmp.set(c), error: (e) => this.mensaje.set(mensajeError(e)) });
        break;
    }
  }

  dimensionesDisponibles(): [string, string][] {
    const claves = this.medida.startsWith('orden_') ? ['producto', 'franja', 'tipo_franja'] : Object.keys(DIMENSIONES);
    return claves.map((k) => [k, DIMENSIONES[k]] as [string, string]);
  }

  ajustarDimension(): void {
    if (!this.dimensionesDisponibles().some((d) => d[0] === this.por)) this.por = 'tipo_franja';
  }

  cargarEstadisticas(): void {
    this.api.estadisticas({ medida: this.medida, por: this.por, fecha: this.fecha, origen: this.origen }).subscribe({
      next: (e) => this.est.set(e), error: (e) => { this.est.set(null); this.mensaje.set(mensajeError(e)); },
    });
  }

  maximoPromedio(): number { return Math.max(1, ...(this.est()?.filas ?? []).map((f) => f.promedio)); }
  maxAcum(): number {
    return Math.max(1, ...(this.acum()?.estaciones ?? []).flatMap((e) => e.franjas.map((f) => f.maximo)));
  }
  ancho(valor: number, maximo: number): number { return Math.min(100, (valor / maximo) * 100); }

  verRuta(id: number): void {
    this.ordenSel.set(id);
    this.api.rutaCritica(id).subscribe({ next: (r) => this.ruta.set(r), error: (e) => this.mensaje.set(mensajeError(e)) });
  }

  aportes(m: Record<string, number>): [string, number][] { return Object.entries(m).sort((a, b) => b[1] - a[1]); }
  nombresRuta(c: { tarea: string }[]): string { return c.map((x) => x.tarea).join(' → '); }
  clase(s: string): string { return CLASE_SEMAFORO[s] ?? 'text-bg-secondary'; }

  exportar(ruta: string, p: Record<string, string>, nombre: string): void {
    this.api.descargarCsv(ruta, p, nombre).subscribe({ error: (e) => this.mensaje.set(mensajeError(e, 'No se pudo exportar')) });
  }
}
