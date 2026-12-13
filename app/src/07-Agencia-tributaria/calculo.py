# todo en centimos y con enteros
# no uso float: en python no es exacto (por eso va en centimos con int)
MINIMO_EXENTO = 555_000

TRAMOS = [
    (1_245_000, 19),
    (2_020_000, 24),
    (3_520_000, 30),
    (6_000_000, 37),
    (30_000_000, 45),
    (10**12, 47),
]


def cuota_integra(ingresos_cent):
    base = max(0, ingresos_cent - MINIMO_EXENTO) #max para evitar base negativa
    #impuesto progresivo (cada porcentaje va con lo q cae dentro de su tramo)
    cuota = 0
    inicio_tramo = 0
    for fin_tramo, porcentaje in TRAMOS:
        if base <= inicio_tramo:
            break
        parte = min(base, fin_tramo) - inicio_tramo
        cuota += parte * porcentaje // 100
        inicio_tramo = fin_tramo
    return cuota


def liquidar(ingresos_cent, retenciones_cent):
    cuota = cuota_integra(ingresos_cent)
    diferencia = cuota - retenciones_cent #positiva-> pagar; negativa-> devolver; 0=0
    if diferencia > 0:
        resultado = "a_pagar"
    elif diferencia < 0:
        resultado = "a_devolver"
    else:
        resultado = "cero"
    return {"resultado": resultado, "cuota_cent": cuota, "retenciones_cent": retenciones_cent,
            "importe_cent": abs(diferencia)}
