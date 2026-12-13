import { HttpErrorResponse, HttpInterceptorFn } from '@angular/common/http';
import { inject } from '@angular/core';
import { catchError, throwError } from 'rxjs';
import { AuthService } from './auth.service';

/**
 * Agrega el token a cada solicitud a la API. Si el servidor responde 401 (token inválido o sesión vencida por 8 h de
 * inactividad), limpia la sesión y vuelve al inicio de sesión.
 */
export const tokenInterceptor: HttpInterceptorFn = (req, next) => {
  const auth = inject(AuthService);
  const token = auth.sesion()?.token;
  const conToken = token ? req.clone({ setHeaders: { Authorization: `Token ${token}` } }) : req;
  return next(conToken).pipe(
    catchError((err: HttpErrorResponse) => {
      if (err.status === 401 && !req.url.endsWith('/auth/login/')) auth.limpiar();
      return throwError(() => err);
    }),
  );
};
