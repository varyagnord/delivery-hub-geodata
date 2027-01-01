<?php
/** Build the read-only Russian address database, never invoked from OpenCart. */
if (PHP_SAPI!=='cli') exit(2);
require __DIR__.'/../../src/core/Origin.php';
require __DIR__.'/../../src/core/RussianAddress.php';
require __DIR__.'/../../src/core/HouseAtlas.php';
use DeliveryHub\RussianAddress as Key;
use DeliveryHub\HouseAtlas as Atlas;

if (($argv[1]??'')==='keys') {
    $streets=$zones=$towns=$houses=[];
    while (($line=fgets(STDIN))!==false) {
        $parts=explode("\t",rtrim($line,"\r\n"));
        if (count($parts)!==8) throw new RuntimeException('Invalid input row');
        [$city,$street,$house,$zone,$code,$zip,$y,$x]=$parts;
        if (strlen($street)>200||strlen($house)>64||strlen($city)>180||
            !preg_match('/^\d{9}$/D',$y)||!preg_match('/^-?\d{8,10}$/D',$x)) continue;
        if (count($streets)>250000) $streets=[];
        if (count($houses)>120000) $houses=[];
        $town=$towns[$city]??($towns[$city]=Key::town($city));
        [$name,$type]=$streets[$street]??($streets[$street]=Key::street($street));
        $number=$houses[$house]??($houses[$house]=Key::number($house));
        $region=$zones[$zone]??($zones[$zone]=Key::zone($zone));
        if ($town===''||$name===''||$number===''||$y<400000000||$y>850000000||abs((int)$x)>1800000000) continue;
        $zip=preg_match('/^[1-9]\d{5}$/D',$zip)?$zip:'';
        printf("%04x\t%s\n",Atlas::bucket($town,$name),implode("\t",[$town,$name,$type,$region,$code,$number,$zip,
            (int)round($y/100),(int)round($x/100)]));
    }
    exit;
}
if (($argv[1]??'')!=='pack'||count($argv)!==5||!in_array($argv[3],['ru','local'],true)
    ||!preg_match('/^\d{4}-\d\d-\d\d$/D',$argv[4])) throw new RuntimeException('pack PATH ru|local YYYY-MM-DD');
$tmp=$argv[2].'.building';
$f=fopen($tmp,'wb');
if (!$f||fseek($f,Atlas::HEADER+4*(Atlas::BUCKETS+1))!==0) throw new RuntimeException('Cannot write');
$index=$block='';$next=$count=0;
function flushPage($f,string $block,string &$index): void
{
    $index.=pack('N',ftell($f));
    if ($block==='') return;
    if (strlen($block)>Atlas::LIMIT) throw new RuntimeException('Page too large');
    $data=gzcompress($block,6);
    if (!$data||fwrite($f,$data)!==strlen($data)) throw new RuntimeException('Incomplete write');
}
$stats=[];$prefixes=[];
while (($line=fgets(STDIN))!==false) {
    $n=hexdec(substr($line,0,4));
    if ($n<$next||$line[4]!=="\t") throw new RuntimeException('Expecting sorted address rows');
    while ($n>$next) { flushPage($f,$block,$index);$block='';$next++; }
    $block.=substr($line,5);
    $fields=explode("\t",$line,9);
    $code=$fields[5];
    if ($fields[7]!==''&&preg_match('/^[A-Z]{2,3}$/D',$code)) {
        $prefix=substr($fields[7],0,3);
        $prefixes[$prefix][$code]=($prefixes[$prefix][$code]??0)+1;
    }
    $stats[$code]=1+($stats[$code]??0);
    $count++;
}
while ($next<Atlas::BUCKETS) { flushPage($f,$block,$index);$block='';$next++; }
if (!$count||ftell($f)>=4294967296) throw new RuntimeException('Invalid file size');
$index.=pack('N',ftell($f));
rewind($f);
// Infer only well-supported postal areas for detecting conflicting town names.
$areas=str_repeat(' ',3000);
foreach ($prefixes as $prefix=>$codes) {
    $n=max($codes);
    if ($n<50||$n<.99*array_sum($codes)) continue;
    $code=array_search($n,$codes,true);
    $areas=substr_replace($areas,str_pad($code,3),(int)$prefix*3,3);
}
$metadata=['scope'=>$argv[3],'date'=>$argv[4],'count'=>$count,'license'=>'ODbL-1.0','source'=>'OpenStreetMap contributors'];
if (trim($areas)!=='') $metadata['areas']=base64_encode(gzcompress($areas,9));
$meta=json_encode($metadata,JSON_UNESCAPED_SLASHES);
if (strlen(Atlas::MAGIC.$meta)>Atlas::HEADER) throw new RuntimeException('Header overflow');
$header=str_pad(Atlas::MAGIC.$meta,Atlas::HEADER).$index;
if (fwrite($f,$header)!==strlen($header)||!fclose($f)||!rename($tmp,$argv[2])) throw new RuntimeException('Commit failed');
ksort($stats);
echo $meta,"\n",json_encode($stats),"\n";
