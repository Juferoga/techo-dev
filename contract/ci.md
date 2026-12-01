# Integración continua

`techo-ci` publica workflows reutilizables (`workflow_call`). Cada repo tiene `.github/workflows/ci.yml` que llama a uno:

```yaml
jobs:
  ci:
    uses: Juferoga/techo-ci/.github/workflows/<stack>.yml@main
```

| Workflow | Para |
| --- | --- |
| `java.yml` | Spring Boot, Quarkus y la librería Java |
| `node.yml` | NestJS, Express, React y funciones Node |
| `angular.yml` | Angular |
| `python.yml` | Python, funciones Python y los repos `techo`, `techo-db` y `techo-dev` |
| `terraform.yml` | `techo-infra` y `techo-monitoring`: `terraform fmt -check`, `init -backend=false` y `validate` |

- Los workflows de aplicación construyen la etapa `test` del `Dockerfile` de la raíz y después la imagen final, igual que en local. Así no se instala ningún SDK en el runner.
- Entrada opcional `build-contexts`: una línea por contexto, con la forma `nombre=propietario/repo`. Cada uno se descarga de su rama por defecto y se pasa como `--build-context nombre=<carpeta>`. Se usan `commons=Juferoga/techo-java-commons` y `brand=Juferoga/ud-manual-marca`.
- Entrada opcional `build-runtime` (booleana, por defecto verdadera).
- Entrada de `terraform.yml`: `directories`, un arreglo JSON de carpetas con configuración raíz (por defecto `["."]`).
- Permisos mínimos (`contents: read`) y acciones fijadas a una versión exacta.
- Único secreto: `contexts-token`, opcional, de solo lectura, para descargar contextos privados. El repo que lo use declara `secrets: {contexts-token: ${{ secrets.CONTEXTS_TOKEN }}}`.
- La lógica propia se comparte solo con mecanismos documentados por GitHub.
- Disparadores del repo que llama: `push` a `main`, tags `dev-v*`, `staging-v*` y `v*`, y todo `pull_request`. Un tag solo verifica; no publica ni despliega.
- Todo es privado hoy: `techo-ci` necesita habilitar el acceso de Actions para los repos de la cuenta. Es un paso manual de la persona.
