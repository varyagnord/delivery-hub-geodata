<?php
/** The same canonical keys at build time and in checkout. One line in, one line out. */
if (PHP_SAPI!=='cli') exit(2);
require __DIR__.'/../../src/core/Origin.php';
require __DIR__.'/../../src/core/RussianAddress.php';
use DeliveryHub\RussianAddress as Key;
while (($line=fgets(STDIN))!==false) {
    $s=rtrim(substr($line,1),"\r\n");
    switch ($line[0]) {
        case 'z': $key=Key::zone($s);break;
        case 'c': $key=Key::town($s);break;
        case 's': $key=implode("\t",Key::street($s));break;
        case 'h': $key=Key::number($s);break;
        default: exit(3);
    }
    echo $key,"\n";
}
