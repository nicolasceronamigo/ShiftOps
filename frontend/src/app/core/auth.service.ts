import { HttpClient } from '@angular/common/http';
import { Injectable, computed, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { Observable, tap } from 'rxjs';
import { API_URL } from './api.config';
import { Sesion } from './modelos';

/**
 * Sesión del usuario en el navegador.
 *
 * El token (django-rest-knox) se guarda en localStorage para que la pantalla de estación, que funciona en modo
 * kiosko, sobreviva a una recarga sin volver a iniciar sesión. Es una decisión del PMV: el riesgo de exposición ante
 * un XSS se acota porque Angular escapa todo lo que muestra (no se usa innerHTML), el token se guarda como hash en el
 * servidor, vence tras 8 h sin uso y se invalida al cerrar sesión. Una implementación productiva puede moverlo a una
 * cookie HttpOnly.
 */
const CLAVE = 'shiftops.sesion';

function leer(): Sesion | null {
  try {
    const v = localStorage.getItem(CLAVE);
    return v ? (JSON.parse(v) as Sesion) : null;
  } catch {
    return null;
  }
}

@Injectable({ providedIn: 'root' })
export class AuthService {
  private http = inject(HttpClient);
  private router = inject(Router);
  readonly sesion = signal<Sesion | null>(leer());
  readonly rol = computed(() => this.sesion()?.rol ?? null);

  /** Inicia sesión y guarda token y rol; el rol decide la pantalla de inicio y el menú (RF-13). */
  login(nombre: string, password: string): Observable<Sesion> {
    return this.http.post<Sesion>(`${API_URL}/auth/login/`, { nombre, password }).pipe(
      tap((s) => {
        this.sesion.set(s);
        try { localStorage.setItem(CLAVE, JSON.stringify(s)); } catch { /* modo privado */ }
      }),
    );
  }

  /** Invalida el token en el servidor y limpia la sesión local. */
  logout(): void {
    this.http.post(`${API_URL}/auth/logout/`, {}).subscribe({ error: () => undefined });
    this.limpiar();
  }

  /** Limpia la sesión local sin llamar al servidor (se usa también cuando el token venció: respuesta 401). */
  limpiar(): void {
    this.sesion.set(null);
    try { localStorage.removeItem(CLAVE); } catch { /* modo privado */ }
    this.router.navigate(['/login']);
  }

  /** Pantalla de inicio según el rol: supervisión al panel, PANTALLA a la estación; POS no tiene pantallas. */
  inicioSegunRol(): string {
    const rol = this.rol();
    if (rol === 'ADMINISTRADOR' || rol === 'ENCARGADO') return '/panel';
    return rol === 'PANTALLA' ? '/estacion' : '/login';  // POS solo usa la API de órdenes, sin pantallas
  }
}
