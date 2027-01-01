<?php
namespace DeliveryHub;

/** Read-only, versioned data file shared by editions. No PHP from the data pack is executed. */
final class HouseAtlas
{
    const MAGIC="DHADR01\n", HEADER=1024, BUCKETS=65536, LIMIT=4194304;
    public static function bucket(string $city,string $street): int
    {
        return hexdec(substr(hash('sha256',$city."\t".$street),0,4));
    }
}
