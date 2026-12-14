import { Component, HostListener, OnDestroy, OnInit, inject, signal } from '@angular/core';
import { DatePipe } from '@angular/common';
import { Subscription, interval, startWith, switchMap } from 'rxjs';
import { ApiService } from '../../core/api.service';
import { AuthService } from '../../core/auth.service';
import { mmss, porcentaje } from '../../core/formato';
import { Tablero } from '../../core/modelos';

/** Teclas aceptadas: 1–6 del teclado (TecladoSimulado, PMV) y F1–F6 del receptor de los botones (BotonInalambrico).
 *  Se envían tal cual: el backend elige el dispositivo y F1–F6 equivalen a 1–6. */
const TECLAS = new Set(['1', '2', '3', '4', '5', '6', 'F1', 'F2', 'F3', 'F4', 'F5', 'F6']);

/**
 * Pantalla de estación (Tabla 9 del Informe de Diagnóstico): una columna por estación con el lote en curso y su
 * semáforo (RF-11), la cola por orden de disponibilidad (RF-03), las tareas bloqueadas, las tandas planificadas de la
 * Freidora (RF-17) y el holding con su hora límite en Despacho (RF-04).
 *
 * Captura las teclas del teclado o del receptor de los botones y las envía al servidor, que asigna la hora (RNF-07).
 * Se actualiza consultando el tablero cada segundo y, además, de inmediato tras cada pulsación (RNF-02).
 */
@Component({
  selector: 'app-estacion',
  standalone: true,
  imports: [DatePipe],
  templateUrl: './estacion.component.html',
  styleUrl: './estacion.component.css',
})
export class EstacionComponent implements OnInit, OnDestroy {
  private api = inject(ApiService);
  auth = inject(AuthService);
  tablero = signal<Tablero | null>(null);
  aviso = signal('');
  sinConexion = signal(false);
  mmss = mmss;
  porcentaje = porcentaje;
  holdingDe(estacionId: number) {
    return (this.tablero()?.holding ?? []).filter((h) => h.estacion === estacionId);
  }
  private sub?: Subscription;
  /**
   * Pulsaciones en espera de respuesta, por tecla de estación (F2 y 2 son la misma estación). Bloquear por estación
   * evita registrar dos veces la misma pulsación mientras el servidor responde, sin impedir que otra estación envíe la
   * suya al mismo tiempo. El servidor además bloquea la fila de la estación (select_for_update), así que dos
   * pulsaciones concurrentes nunca inician dos lotes en una misma estación.
   */
  private enCurso = new Set<string>();

  ngOnInit(): void {
    // Las demás pantallas se actualizan consultando cada 1 s (RNF-02: ≤ 2 s).
    this.sub = interval(1000).pipe(startWith(0), switchMap(() => this.api.tablero())).subscribe({
      next: (t) => { this.tablero.set(t); this.sinConexion.set(false); },
      error: () => this.sinConexion.set(true),
    });
  }

  ngOnDestroy(): void {
    this.sub?.unsubscribe();
  }

  @HostListener('window:keydown', ['$event'])
  tecla(ev: KeyboardEvent): void {
    const tecla = TECLAS.has(ev.key) ? ev.key : '';
    if (!tecla || ev.repeat) return;
    ev.preventDefault();
    const estacion = tecla.replace(/^F/i, '');   // F1–F6 del receptor equivalen a 1–6
    if (this.enCurso.has(estacion)) return;
    this.enCurso.add(estacion);
    this.api.pulsar(tecla).subscribe({
      next: (r) => {
        const textos: Record<string, string> = { INICIO: 'Lote iniciado', TERMINO: 'Lote terminado',
          SIN_TAREA: 'Sin tarea en la cola', TECLA_DESCONOCIDA: `Tecla ${tecla} sin estación asignada` };
        this.aviso.set(`${r.estacion ?? ''} · ${textos[r.accion] ?? r.accion}`);
        this.enCurso.delete(estacion);
        // La pantalla que capturó la tecla se actualiza de inmediato, sin esperar la consulta (RNF-02: ≤ 1 s).
        this.api.tablero().subscribe({
          next: (t) => { this.tablero.set(t); this.sinConexion.set(false); },
          error: () => this.sinConexion.set(true),
        });
      },
      error: () => {
        this.enCurso.delete(estacion);
        this.aviso.set('No se pudo registrar la pulsación: presione de nuevo');
        this.sinConexion.set(true);
      },
    });
  }
}
