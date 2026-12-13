import { Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { forkJoin } from 'rxjs';
import { ApiService } from '../../core/api.service';
import { AuthService } from '../../core/auth.service';
import { mensajeError } from '../../core/formato';
import { Dependencia, Estacion, ItemMenu, Tarea, TareaEstacion, TareaItem } from '../../core/modelos';

/**
 * Recetas (RF-02): productos del menú, sus tareas, la estación de cada tarea y las dependencias entre tareas.
 * El encargado y el administrador pueden editarlas; el sistema rechaza ciclos y tareas sin estación.
 */
@Component({
  selector: 'app-recetas',
  standalone: true,
  imports: [FormsModule],
  templateUrl: './recetas.component.html',
  styleUrl: './recetas.component.css',
})
export class RecetasComponent implements OnInit {
  private api = inject(ApiService);
  auth = inject(AuthService);
  items = signal<ItemMenu[]>([]);
  tareas = signal<Tarea[]>([]);
  pasos = signal<TareaItem[]>([]);
  tarEst = signal<TareaEstacion[]>([]);
  deps = signal<Dependencia[]>([]);
  estaciones = signal<Estacion[]>([]);
  itemId = signal<number | null>(null);
  mensaje = signal('');
  esError = signal(false);
  nuevoItem = '';
  nuevaTarea: { nombre: string; cantidad_lote: number; estacion: number | null } = { nombre: '', cantidad_lote: 1, estacion: null };
  pasoTarea: number | null = null;

  ngOnInit(): void { this.cargar(); }

  cargar(): void {
    forkJoin({
      items: this.api.lista<ItemMenu>('items'), tareas: this.api.lista<Tarea>('tareas'),
      pasos: this.api.lista<TareaItem>('tareas-items'), te: this.api.lista<TareaEstacion>('tareas-estaciones'),
      deps: this.api.lista<Dependencia>('dependencias'), est: this.api.lista<Estacion>('estaciones'),
    }).subscribe({
      next: (r) => {
        this.items.set(r.items); this.tareas.set(r.tareas); this.pasos.set(r.pasos); this.tarEst.set(r.te);
        this.deps.set(r.deps); this.estaciones.set(r.est.filter((e) => e.activo));
        if (this.itemId() === null && r.items.length) this.itemId.set(r.items[0].id);
      },
      error: (e) => this.aviso(mensajeError(e), true),
    });
  }

  private aviso(texto: string, error = false): void { this.mensaje.set(texto); this.esError.set(error); }

  itemActual(): ItemMenu | undefined { return this.items().find((i) => i.id === this.itemId()); }
  pasosDe(item: number): TareaItem[] { return this.pasos().filter((p) => p.item === item); }
  dependenciasDe(paso: number): Dependencia[] { return this.deps().filter((d) => d.tarea_item === paso); }
  nombreTarea(id: number): string { return this.tareas().find((t) => t.id === id)?.nombre ?? `#${id}`; }
  nombreDePaso(pasoId: number): string {
    const p = this.pasos().find((x) => x.id === pasoId);
    return p ? this.nombreTarea(p.tarea) : `#${pasoId}`;
  }
  estacionDeTarea(tarea: number): string {
    const te = this.tarEst().find((x) => x.tarea === tarea);
    return this.estaciones().find((e) => e.id === te?.estacion)?.nombre ?? 'sin estación';
  }

  crearItem(): void {
    this.api.crear<ItemMenu>('items', { nombre: this.nuevoItem.trim() }).subscribe({
      next: (i) => { this.nuevoItem = ''; this.itemId.set(i.id); this.aviso(`Producto «${i.nombre}» creado`); this.cargar(); },
      error: (e) => this.aviso(mensajeError(e), true),
    });
  }

  alternarItem(i: ItemMenu): void {
    this.api.actualizar('items', i.id, { activo: !i.activo }).subscribe({
      next: () => { this.aviso(`«${i.nombre}» ${i.activo ? 'desactivado' : 'activado'}`); this.cargar(); },
      error: (e) => this.aviso(mensajeError(e), true),
    });
  }

  crearTarea(): void {
    const t = this.nuevaTarea;
    this.api.crear<Tarea>('tareas', { nombre: t.nombre.trim(), cantidad_lote: t.cantidad_lote }).subscribe({
      next: (nueva) => this.api.crear('tareas-estaciones', { tarea: nueva.id, estacion: t.estacion }).subscribe({
        next: () => { this.nuevaTarea = { nombre: '', cantidad_lote: 1, estacion: null }; this.aviso('Tarea creada'); this.cargar(); },
        error: (e) => { this.aviso(mensajeError(e), true); this.cargar(); },
      }),
      error: (e) => this.aviso(mensajeError(e), true),
    });
  }

  cambiarLote(t: Tarea, ev: Event): void {
    const valor = Number((ev.target as HTMLInputElement).value);
    this.api.actualizar('tareas', t.id, { cantidad_lote: valor }).subscribe({
      next: () => { this.aviso(`Cantidad por lote de «${t.nombre}»: ${valor}`); this.cargar(); },
      error: (e) => { this.aviso(mensajeError(e), true); this.cargar(); },
    });
  }

  agregarPaso(item: number): void {
    this.api.crear('tareas-items', { tarea: this.pasoTarea, item }).subscribe({
      next: () => { this.pasoTarea = null; this.aviso('Tarea agregada al proceso'); this.cargar(); },
      error: (e) => this.aviso(mensajeError(e), true),
    });
  }

  quitarPaso(p: TareaItem): void {
    this.api.eliminar('tareas-items', p.id).subscribe({
      next: () => { this.aviso('Tarea quitada del proceso'); this.cargar(); },
      error: (e) => this.aviso(mensajeError(e), true),
    });
  }

  agregarDependencia(p: TareaItem, ev: Event): void {
    const el = ev.target as HTMLSelectElement;
    if (!el.value) return;
    const pred = Number(el.value);
    el.value = '';
    this.api.crear('dependencias', { tarea_item: p.id, tarea_predecesora: pred }).subscribe({
      next: () => { this.aviso('Dependencia agregada'); this.cargar(); },
      error: (e) => this.aviso(mensajeError(e), true),
    });
  }

  quitarDependencia(d: Dependencia): void {
    this.api.eliminar('dependencias', d.id).subscribe({
      next: () => { this.aviso('Dependencia eliminada'); this.cargar(); },
      error: (e) => this.aviso(mensajeError(e), true),
    });
  }
}
