import { Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { forkJoin } from 'rxjs';
import { ApiService } from '../../core/api.service';
import { mensajeError } from '../../core/formato';
import { Ajustes, Boton, Estacion } from '../../core/modelos';

const TECLAS = ['1', '2', '3', '4', '5', '6'];
const CLAVES_AJUSTE = ['semaforo_verde', 'semaforo_amarillo', 'umbral_utilizacion', 'incremento'];

/**
 * Configuración (Administrador): estaciones y botones (RF-01), rangos del semáforo, umbral de utilización
 * e incremento (RNF-09: parámetros modificables sin tocar el código).
 */
@Component({
  selector: 'app-config',
  standalone: true,
  imports: [FormsModule],
  templateUrl: './config.component.html',
  styleUrl: './config.component.css',
})
export class ConfigComponent implements OnInit {
  private api = inject(ApiService);
  estaciones = signal<Estacion[]>([]);
  botones = signal<Boton[]>([]);
  ajustes = signal<Ajustes | null>(null);
  mensaje = signal('');
  esError = signal(false);
  claves = CLAVES_AJUSTE;
  porcentajes: Record<string, number> = {};
  nueva = { nombre: '', capacidad_personal: 1, umbral_alerta_tiempo: 120 };

  ngOnInit(): void { this.cargar(); }

  private aviso(texto: string, error = false): void { this.mensaje.set(texto); this.esError.set(error); }

  cargar(): void {
    forkJoin({ e: this.api.lista<Estacion>('estaciones'), b: this.api.lista<Boton>('botones'), a: this.api.ajustes() }).subscribe({
      next: (r) => {
        this.estaciones.set(r.e); this.botones.set(r.b); this.ajustes.set(r.a);
        this.porcentajes = Object.fromEntries(CLAVES_AJUSTE.map((k) => [k, Math.round(r.a.valores[k] * 1000) / 10]));
      },
      error: (e) => this.aviso(mensajeError(e), true),
    });
  }

  botonesDe(estacion: number): Boton[] { return this.botones().filter((b) => b.estacion === estacion); }
  teclasLibres(): string[] { const usadas = new Set(this.botones().map((b) => b.tecla_asignada)); return TECLAS.filter((t) => !usadas.has(t)); }

  crearEstacion(): void {
    this.api.crear('estaciones', { ...this.nueva, nombre: this.nueva.nombre.trim() }).subscribe({
      next: () => { this.nueva = { nombre: '', capacidad_personal: 1, umbral_alerta_tiempo: 120 }; this.aviso('Estación creada'); this.cargar(); },
      error: (e) => this.aviso(mensajeError(e), true),
    });
  }

  guardarEstacion(e: Estacion): void {
    this.api.actualizar('estaciones', e.id, { capacidad_personal: e.capacidad_personal, umbral_alerta_tiempo: e.umbral_alerta_tiempo }).subscribe({
      next: () => { this.aviso(`Estación «${e.nombre}» actualizada`); this.cargar(); },
      error: (err) => { this.aviso(mensajeError(err), true); this.cargar(); },
    });
  }

  alternar(e: Estacion): void {
    this.api.actualizar('estaciones', e.id, { activo: !e.activo }).subscribe({
      next: () => { this.aviso(`Estación «${e.nombre}» ${e.activo ? 'desactivada' : 'activada'}`); this.cargar(); },
      error: (err) => this.aviso(mensajeError(err), true),
    });
  }

  asignarTecla(e: Estacion, ev: Event): void {
    const el = ev.target as HTMLSelectElement;
    const tecla = el.value;
    el.value = '';
    if (!tecla) return;
    this.api.crear('botones', { estacion: e.id, tecla_asignada: tecla }).subscribe({
      next: () => { this.aviso(`Tecla ${tecla} asignada a «${e.nombre}»`); this.cargar(); },
      error: (err) => this.aviso(mensajeError(err), true),
    });
  }

  quitarBoton(b: Boton): void {
    this.api.eliminar('botones', b.id).subscribe({
      next: () => { this.aviso(`Tecla ${b.tecla_asignada} liberada`); this.cargar(); },
      error: (err) => this.aviso(mensajeError(err), true),
    });
  }

  guardarAjustes(): void {
    const valores = Object.fromEntries(CLAVES_AJUSTE.map((k) => [k, Number(this.porcentajes[k]) / 100]));
    this.api.guardarAjustes(valores).subscribe({
      next: () => { this.aviso('Parámetros guardados y aplicados'); this.cargar(); },
      error: (e) => this.aviso(mensajeError(e), true),
    });
  }
}
