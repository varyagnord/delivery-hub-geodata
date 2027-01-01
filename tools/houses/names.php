<?php
/** Build the original-spelling companion index from grouped street counts. */
if (PHP_SAPI!=='cli') exit(2);
require __DIR__.'/../../src/core/Origin.php';
require __DIR__.'/../../src/core/RussianAddress.php';
use DeliveryHub\RussianAddress as Key;
function page($s) {return hexdec(substr(hash('sha256',$s),0,3));}
$places=$blocks=$zones=$roads=[];
while ($line=fgets(STDIN)) {
    [$count,$row]=explode(' ',ltrim($line),2);
    [$town,$street,$zone,$code]=explode("\t",rtrim($row,"\r\n"));
    if (!$town || !$street || strlen($town)>180 || strlen($street)>200 || strlen($zone)>200 ||
        preg_match('/[<>\x00-\x1f]/u',$town.$street.$zone)) continue;
    $name=Key::town($town);
    if (!preg_match('/^../u',$name,$m)) continue;
    $id=$town."\t".$zone."\t".$code;
    $places[$id]=($places[$id]??0)+(int)$count;
    $p=page('s'.$name);
    $region=$zones[$zone]??($zones[$zone]=Key::zone($zone));
    [$key,$type]=$roads[$street]??($roads[$street]=Key::street($street));
    if (count($roads)>100000) $roads=[];
    $blocks[$p]=($blocks[$p]??'')."s\t$name\t$code\t$street\t$count\t$zone\t$key\t$type\t$region\n";
}
arsort($places,SORT_NUMERIC);
foreach ($places as $id=>$count) {
    [$town,$zone]=explode("\t",$id,3);
    $key=Key::town($town);
    $region=$zones[$zone];
    preg_match('/^../u',Key::town($town),$m);
    $p=page('c'.$m[0]);
    $blocks[$p]=($blocks[$p]??'')."c\t$id\t$count\t$key\t$region\n";
}
$handle=fopen($argv[1].'.building','wb');
$index='DHNAME1'."\n";
fseek($handle,8+4*4097);
for ($i=0;$i<4096;$i++) {
    $index.=pack('N',ftell($handle));
    if (empty($blocks[$i])) continue;
    $buffer=gzcompress($blocks[$i],7);
    if (strlen($blocks[$i])>4194304||fwrite($handle,$buffer)!==strlen($buffer)) throw new RuntimeException('Page overflow');
}
$index.=pack('N',ftell($handle));
rewind($handle);
if (fwrite($handle,$index)!==strlen($index)||!fclose($handle)||!rename($argv[1].'.building',$argv[1])) exit(1);
echo count($places)," places\n";
