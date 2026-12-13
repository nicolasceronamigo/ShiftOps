import { inject } from '@angular/core';
import { CanActivateFn, Router } from '@angular/router';
import { AuthService } from './auth.service';

/** Permite entrar solo a los roles indicados en data.roles de la ruta (RF-13). */
export const rolGuard: CanActivateFn = (route) => {
  const auth = inject(AuthService);
  const router = inject(Router);
  const rol = auth.rol();
  if (!rol) return router.parseUrl('/login');
  const permitidos = (route.data?.['roles'] as string[] | undefined) ?? [];
  if (permitidos.length === 0 || permitidos.includes(rol)) return true;
  const destino = auth.inicioSegunRol();
  if (destino === '/login') { auth.limpiar(); return false; }
  return router.parseUrl(destino);
};
