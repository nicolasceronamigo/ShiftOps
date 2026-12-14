import { Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { AuthService } from '../../core/auth.service';

/** Inicio de sesión. Tras autenticar, envía a cada rol a su pantalla de inicio; el rol POS no tiene pantallas. */
@Component({
  selector: 'app-login',
  standalone: true,
  imports: [FormsModule],
  templateUrl: './login.component.html',
  styleUrl: './login.component.css',
})
export class LoginComponent {
  private auth = inject(AuthService);
  private router = inject(Router);
  nombre = '';
  clave = '';
  error = signal('');
  cargando = signal(false);

  entrar(): void {
    // Validación en el cliente (la API repite la validación): campos obligatorios y largo máximo.
    if (!this.nombre.trim() || !this.clave || this.nombre.length > 60 || this.clave.length > 128) {
      this.error.set('Ingrese usuario y contraseña con el largo permitido');
      return;
    }
    this.cargando.set(true);
    this.error.set('');
    this.auth.login(this.nombre, this.clave).subscribe({
      next: () => {
        const destino = this.auth.inicioSegunRol();
        if (destino === '/login') {
          this.error.set('El rol POS solo registra órdenes mediante la API; no tiene pantallas.');
          this.cargando.set(false);
          this.auth.logout();
          return;
        }
        this.router.navigateByUrl(destino);
      },
      error: (e) => {
        this.error.set(e.status === 0 ? 'No hay conexión con el servidor' : 'Usuario o contraseña incorrectos');
        this.cargando.set(false);
      },
    });
  }
}
