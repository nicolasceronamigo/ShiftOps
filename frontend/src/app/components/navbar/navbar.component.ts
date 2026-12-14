import { Component, inject } from '@angular/core';
import { RouterLink, RouterLinkActive } from '@angular/router';
import { AuthService } from '../../core/auth.service';

/**
 * Barra de navegación (RF-13). Muestra solo las opciones permitidas para el rol: la Vista 1 y Configuración son del
 * Administrador. En pantallas angostas se pliega en un botón de menú (Bootstrap collapse).
 */
@Component({
  selector: 'app-navbar',
  standalone: true,
  imports: [RouterLink, RouterLinkActive],
  templateUrl: './navbar.component.html',
  styleUrl: './navbar.component.css',
})
export class NavbarComponent {
  auth = inject(AuthService);
}
