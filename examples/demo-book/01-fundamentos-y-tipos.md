<!-- Licencia: CC0 1.0 Universal (Dominio Público). Material demo original creado para Study Engine. -->

# Capítulo 1: Fundamentos del entorno Go y tipos básicos

> Edición de referencia: Go 1.21+ (compatible con versiones modernas de Go 1.2x).

## 1.1 Módulos, paquetes y toolchain de Go

Todo proyecto moderno en Go se organiza alrededor de un **módulo**, definido por un archivo `go.mod` en la raíz del proyecto. Un módulo agrupa uno o más **paquetes** (`package`), que son la unidad de compilación y encapsulación en Go.

Para inicializar un módulo local sin depender de repositorios externos basta con ejecutar:

```bash
go mod init ejemplo/demo
```

El archivo `go.mod` fija la ruta del módulo y la versión mínima del compilador Go. Dentro del directorio, todos los archivos `.go` que comparten carpeta deben declarar el mismo nombre de paquete (por ejemplo `package main` para un binario ejecutable o `package conversor` para una librería reutilizable).

La toolchain oficial incluye en un solo binario las herramientas esenciales del día a día:

- `go test ./...` ejecuta las pruebas automatizadas del módulo.
- `gofmt -l .` comprueba si algún archivo no respeta el formato oficial de Go.
- `go vet ./...` analiza el código en busca de errores sospechosos antes de ejecutarlo.

### Convenciones y visibilidad

En Go no existen palabras clave `public` ni `private`. La visibilidad se determina exclusivamente por la primera letra del identificador:

- Un identificador que empieza con **mayúscula** (por ejemplo `CalcularTotal`) es **exportado** y accesible desde otros paquetes.
- Un identificador que empieza con **minúscula** (por ejemplo `normalizarEntrada`) es privado del paquete.

### Trampa común del entorno

Declarar variables o importar paquetes que no se utilizan es un **error de compilación** en Go, no una simple advertencia. Esto obliga a mantener el código limpio desde el primer día.

## 1.2 Variables, tipos básicos, valores cero y constantes

Go es un lenguaje de **tipado estático y fuerte**: toda variable tiene un tipo conocido en tiempo de compilación y no existen conversiones numéricas implícitas entre tipos distintos (por ejemplo, no puedes sumar un `int` y un `float64` sin convertir explícitamente uno de ellos).

Los tipos escalares más usados al comenzar son:

- `int` (entero con signo del tamaño nativo de la arquitectura, usualmente 64 bits).
- `float64` (número en punto flotante de doble precisión IEEE-754).
- `string` (cadena inmutable de bytes codificada habitualmente en UTF-8).
- `bool` (`true` o `false`).

### Declaración y valores cero

Cuando declaras una variable con `var` sin asignarle un valor inicial, Go garantiza un **valor cero** determinista (nunca memoria basura):

```go
package main

import "fmt"

func main() {
	var intentos int     // 0
	var tasa float64     // 0.0
	var usuario string   // ""
	var activo bool      // false

	// Declaración corta con inferencia de tipo dentro de funciones
	mensaje := "Listo para compilar"
	fmt.Println(intentos, tasa, usuario, activo, mensaje)
}
```

La declaración corta `:=` solo puede usarse dentro de funciones; a nivel de paquete debes usar `var` o `const`.

### Constantes tipadas y no tipadas

Las constantes se declaran con `const` y su valor debe conocerse en tiempo de compilación:

```go
const (
	factorIVA     = 0.21
	maxIntentos   = 3
	prefijoLog    = "[APP]"
)
```

Una constante no tipada (como `factorIVA = 0.21`) adopta el tipo compatible del contexto donde se usa, lo cual evita conversiones innecesarias al operar con `float64`.

### Trampas comunes con variables y tipos

1. **División entera inesperada:** `5 / 2` evalúa a `2` (entero), no a `2.5`. Para obtener decimales necesitas operandos `float64` (por ejemplo `float64(5) / 2.0`).
2. **Shadowing accidental con `:=`:** usar `:=` dentro de un bloque interno crea una variable nueva que oculta temporalmente la variable externa del mismo nombre en lugar de reasignarla.
3. **Conversiones explícitas:** convertir `int` a `string` con `string(65)` produce `"A"` (el punto de código Unicode 65), no `"65"`; para formatear enteros a texto se usa `strconv.Itoa` o `fmt.Sprintf`.
