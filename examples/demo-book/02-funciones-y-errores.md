<!-- Licencia: CC0 1.0 Universal (Dominio Público). Material demo original creado para Study Engine. -->

# Capítulo 2: Funciones y manejo explícito de errores

> Edición de referencia: Go 1.21+ (compatible con versiones modernas de Go 1.2x).

## 2.1 Funciones, parámetros tipados y retornos múltiples

Las funciones en Go declaran el tipo después de cada parámetro y colocan el tipo de retorno al final de la firma. Cuando varios parámetros consecutivos comparten el mismo tipo, se puede abreviar:

```go
package finanzas

func AplicarDescuento(precio, porcentaje float64) float64 {
	return precio * (1 - porcentaje/100)
}
```

Una característica central de Go son los **retornos múltiples**. En lugar de empaquetar dos valores en tuplas ad hoc o mutar parámetros de salida, una función puede devolver dos o más valores con claridad:

```go
func DividirConResto(dividendo, divisor int) (int, int) {
	cociente := dividendo / divisor
	resto := dividendo % divisor
	return cociente, resto
}
```

Los argumentos en Go siempre se pasan **por valor** (la función recibe una copia de cada argumento escalar). Mantener funciones pequeñas, puras y con nombres claros facilita escribir pruebas unitarias rápidas.

## 2.2 Manejo explícito de errores (`error`)

Go no utiliza excepciones `try/catch` para el flujo normal de errores esperables (como una entrada inválida o una división por cero). En su lugar, **los errores son valores** que las funciones devuelven normalmente como su **último valor de retorno** mediante el tipo predeclarado `error`.

Un valor `nil` significa que la operación tuvo éxito; un valor distinto de `nil` describe el fallo:

```go
package matematicas

import (
	"errors"
	"fmt"
)

func DividirSeguro(a, b float64) (float64, error) {
	if b == 0 {
		return 0, errors.New("el divisor no puede ser cero")
	}
	return a / b, nil
}

func Porcentaje(parte, total float64) (float64, error) {
	if total <= 0 {
		return 0, fmt.Errorf("total inválido %.2f: debe ser mayor que cero", total)
	}
	razon, err := DividirSeguro(parte, total)
	if err != nil {
		return 0, fmt.Errorf("calculando porcentaje: %w", err)
	}
	return razon * 100, nil
}
```

### Principios idiomáticos de errores en Go

1. **Comprobar el error inmediatamente:** sigue el patrón de retorno temprano (*happy path* alineado a la izquierda):
   ```go
   resultado, err := DividirSeguro(10, 2)
   if err != nil {
       return 0, err
   }
   ```
2. **Envolver contexto con `%w`:** `fmt.Errorf("contexto: %w", err)` añade contexto legible preservando el error original para inspeccionarlo con `errors.Is` o `errors.As`.
3. **Mensajes concisos en minúscula y sin puntuación final:** los errores en Go suelen encadenarse, por lo que la convención oficial evita empezar con mayúscula o terminar con punto.
4. **Cero uso de `panic` para validación normal:** `panic` está reservado a errores irrecuperables de programación, nunca para entradas de usuario inválidas.

### Trampas comunes con funciones y errores

1. **Ignorar errores con `_`:** escribir `valor, _ := DividirSeguro(a, b)` oculta fallos silenciosos y provoca datos corruptos aguas abajo.
2. **Usar el valor retornado sin revisar `err != nil`:** cuando una función devuelve un error no nulo, el resto de valores retornados suele ser su valor cero y no debe asumirse válido.
3. **Confundir `%v` con `%w` en `fmt.Errorf`:** `%v` formatea solo el texto del error y rompe la cadena de inspección de `errors.Is`; usa `%w` cuando quieras propagar el error subyacente.
