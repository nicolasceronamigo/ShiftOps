import { Routes } from '@angular/router';
import { rolGuard } from './core/rol.guard';
import { ConfigComponent } from './pages/config/config.component';
import { EstacionComponent } from './pages/estacion/estacion.component';
import { LoginComponent } from './pages/login/login.component';
import { PanelComponent } from './pages/panel/panel.component';
import { RecetasComponent } from './pages/recetas/recetas.component';
import { ShellComponent } from './pages/shell/shell.component';
import { Vista1Component } from './pages/vista1/vista1.component';
import { Vista2Component } from './pages/vista2/vista2.component';

const SUPERVISION = ['ENCARGADO', 'ADMINISTRADOR'];

/**
 * Rutas por rol (RF-13). La pantalla de estación queda fuera del menú (modo kiosko). Las demás pantallas viven
 * dentro del marco con menú; la Vista 1 y Estaciones y botones son solo del Administrador. El guard rolGuard
 * redirige a la pantalla de inicio del rol si se intenta abrir una ruta no permitida.
 */
export const routes: Routes = [
  { path: 'login', component: LoginComponent },
  { path: 'estacion', component: EstacionComponent, canActivate: [rolGuard],
    data: { roles: ['PANTALLA', 'ENCARGADO', 'ADMINISTRADOR'] } },
  {
    path: '', component: ShellComponent, canActivate: [rolGuard], data: { roles: SUPERVISION },
    children: [
      { path: 'panel', component: PanelComponent },
      { path: 'recetas', component: RecetasComponent },
      { path: 'vista1', component: Vista1Component, canActivate: [rolGuard], data: { roles: ['ADMINISTRADOR'] } },
      { path: 'vista2', component: Vista2Component },
      { path: 'configuracion', component: ConfigComponent, canActivate: [rolGuard], data: { roles: ['ADMINISTRADOR'] } },
      { path: '', pathMatch: 'full', redirectTo: 'panel' },
    ],
  },
  { path: '**', redirectTo: 'estacion' },
];
