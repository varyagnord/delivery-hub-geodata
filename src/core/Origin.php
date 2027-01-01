<?php
namespace DeliveryHub;

/** Origin is a locality, never a customer's address. Offline evidence does not authorise a quote. */
final class Origin
{
    public static function normalize(string $name): string
    {
        $name=preg_replace('/^г\.(?=\pL)/iu','',trim($name));
        $name=preg_replace('/^(?:город|г\.?|пос[её]лок|пгт|село|пос\.?|п\.|ст-ца|д\.|с\.)\s+/iu','',trim($name));
        $name=strtr(strtolower($name),array_combine(preg_split('//u','АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯё',-1,PREG_SPLIT_NO_EMPTY),
            preg_split('//u','абвгдеежзийклмнопрстуфхцчшщъыьэюяе',-1,PREG_SPLIT_NO_EMPTY)));
        return trim(preg_replace('/[\s‐‑–—-]+/u',' ',$name));
    }
}
