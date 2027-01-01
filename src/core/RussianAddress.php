<?php
namespace DeliveryHub;

/** The index builder and checkout use exactly the same keys, without an mbstring dependency. */
final class RussianAddress
{
    private static function lower(string $text): string
    {
        static $map;
        if (!$map) $map=array_combine(preg_split('//u','АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯё',-1,PREG_SPLIT_NO_EMPTY),
            preg_split('//u','абвгдеежзийклмнопрстуфхцчшщъыьэюяе',-1,PREG_SPLIT_NO_EMPTY));
        return trim(preg_replace('/[\s\x{00a0}]+/u',' ',strtr(strtolower($text),$map)));
    }

    public static function town(string $text): string
    {
        $text=preg_replace('/^(?:деревня|станица|рабочий поселок|р\.?п\.?|поселок городского типа|хутор|село|поселок|с\.|д\.)\s+/u','',self::lower($text));
        $name=Origin::normalize($text);
        return in_array($name,['спб','санкт петербург','с петербург'],true)?'санкт петербург':$name;
    }

    public static function zone(string $text): string
    {
        $v=preg_replace('/^г\.(?=\pL)/u','',self::lower($text));
        $v=preg_replace('/\s*\(.*?\)|(?:^|\s)(?:область|обл\.?|край|республика|респ\.?|автономная|автономный округ|ао|город|г\.)(?= |$)/u',' ',$v);
        $v=preg_replace('/[^\pL\d]+/u','',$v);
        return self::zoneAliases()[$v]??$v;
    }

    /** Share region label aliases with forms. Never infer a region from a postal prefix. */
    public static function zoneAliases(): array
    {
        return ['днр'=>'донецкаянародная','лнр'=>'луганскаянародная','еао'=>'еврейская',
            'тува'=>'тыва','хмао'=>'хантымансийскийюгра','хантымансийский'=>'хантымансийскийюгра',
            'янао'=>'ямалоненецкий','нао'=>'ненецкий','якутия'=>'саха','сахаякутия'=>'саха','спб'=>'санктпетербург',
            'чувашская'=>'чувашия','чувашскаячувашия'=>'чувашия','удмуртская'=>'удмуртия','чечня'=>'чеченская',
            'севернаяосетия'=>'севернаяосетияалания','кабардинобалкарская'=>'кабардинобалкария',
            'карачаевочеркесская'=>'карачаевочеркесия','кемеровскаякузбасс'=>'кемеровская',
            'комипермяцкий'=>'пермский','корякский'=>'камчатский','таймырский'=>'красноярский'];
    }

    /** Street type is kept separately so a lane is never silently treated as a street. */
    public static function street(string $raw): array
    {
        $s=self::lower($raw);
        $s=preg_replace('/[‐‑–—]/u','-',$s);
        $types=['ул'=>'ул','улица'=>'ул','проспект'=>'проспект','пр-т'=>'проспект','пр-кт'=>'проспект','просп'=>'проспект',
            'пер'=>'пер','переулок'=>'пер','пл'=>'пл','площадь'=>'пл','проезд'=>'проезд','пр-д'=>'проезд',
            'шоссе'=>'ш','ш'=>'ш','набережная'=>'наб','наб'=>'наб','бульвар'=>'бул','бул'=>'бул','б-р'=>'бул',
            'микрорайон'=>'мкр','мкр'=>'мкр','мкр-н'=>'мкр','аллея'=>'аллея','тракт'=>'тракт','тупик'=>'тупик','туп'=>'тупик',
            'квартал'=>'квартал','кв-л'=>'квартал','линия'=>'линия'];
        $type='';
        if (preg_match('/^([\pL-]+)(?:\.\s*| +)(.+)$/uD',$s,$m) && isset($types[$m[1]])) {
            $type=$types[$m[1]];$s=$m[2];
        } elseif (preg_match('/^(.+?)[ ,]+([\pL-]+)\.?$/uD',$s,$m) && isset($types[$m[2]])) {
            $type=$types[$m[2]];$s=$m[1];
        }
        $s=preg_replace('/^(?:(?:имени |им |им\.\s*)(?:\pL\.\s*){0,3}|(?:\pL\.\s*){2,3})(?=[\pL\d])/u','',$s);
        $s=preg_replace('/ +(?:\pL\.\s*){2,3}$/u','',$s);
        // «пр.» may mean either проспект or проезд. Require a unique address.
        if (!$type) $s=preg_replace('/^пр\.\s*|\s+пр\.$/u','',$s);
        $s=preg_replace('/[^\pL\d]+/u','',$s);
        return [$s,$type];
    }

    public static function number(string $raw): string
    {
        $n=self::lower($raw);
        $n=preg_replace('/^(?:дом|д|здание|зд)\.?\s*(?=\d)/u','',$n);
        $n=strtr($n,['корпус'=>'к','корп.'=>'к','корп'=>'к','строение'=>'с','стр.'=>'с','стр'=>'с','литера'=>'','лит.'=>'','лит'=>'']);
        $n=strtr($n,['a'=>'а','b'=>'в','c'=>'с','e'=>'е','h'=>'н','k'=>'к','m'=>'м','o'=>'о','p'=>'р','t'=>'т','x'=>'х','y'=>'у']);
        $n=preg_replace('/(?<=\d)-(?=[а-яa-z]$)/u','',$n);
        if (preg_match('/\d[\s.,]+\d/u',$n)) return '';
        $n=preg_replace('/[\s.,«»"]+/u','',$n);
        return preg_match('~^\d{1,5}[а-яa-z]?(?:[/\-]\d{1,5}[а-яa-z]?)?(?:[кс]\d{1,4}[а-яa-z]?){0,2}$~uD',$n)?$n:'';
    }

    /** Stop before private details. Never infer a house from a flat, postcode or floor. */
    public static function parts(array $address): ?array
    {
        $city=$address['city']??'';$line=$address['address_1']??'';
        if (!is_string($line)||!is_string($city)||strlen($city)>256||strlen($line)>700||
            !preg_match('//u',$line.$city)) return null;
        $city=self::town($city);
        if (!$city) return null;
        $line=self::lower($line);
        $line=preg_replace('/^\d{6}[,\s]+/u','',$line);
        $line=preg_split('/(?:[,\s;]+)(?:кв(?:артира)?|кв-ра|подъезд|под\.|этаж|офис|помещение|помещ\.|пом\.|комната|домофон)(?=[.\s\d№]|$)/u',$line,2)[0];
        $line=trim($line," ,;");
        if (strpos($line,',')!==false) {
            [$part,$rest]=explode(',',$line,2);
            if (self::town($part)===$city) $line=trim($rest);
        }
        // Some official addresses include an administrative district before the street.
        $line=preg_replace('/^[^,]{1,90} (?:р-н|район|административный округ(?: тер\.?)?), *(?=.+[, ]+\S)/u','',$line);
        // A numbered street can contain digits before the actual house number.
        $suffix='(?:[ -]*[«"]?[а-яa-z][»"]?)?';
        $house='\d{1,5}'.$suffix.'(?: *[/\-] *\d{1,5}'.$suffix.')?'.
            '(?:[ ,]*(?:корпус|корп|к|строение|стр|с)\.? *\d{1,4}'.$suffix.'){0,2}'.
            '(?:[ ,]+(?:литера|лит\.?) *[а-я])?';
        // A village without a street must explicitly carry addr:place equal to the locality.
        if (preg_match('~^(?:(?:д(?:ом)?|здание|владение|домовладение|зд|д?влд)\.? *№? *)?('.$house.')$~uD',$line,$v))
            $line=$city.', '.$v[1];
        if (!preg_match('~^(.+?)[ ,]+(?:(?:д(?:ом)?|здание|владение|домовладение|зд|д?влд)\.? *№? *)?('.$house.')$~uD',$line,$m)) return null;
        if (preg_match('/\d[а-яa-z]?,$/u',trim($m[1])) || preg_match('/\d[а-яa-z]?, *\d+$/u',$line)) return null;
        $number=self::number($m[2]);
        if (!$number) return null;
        [$street,$type]=self::street(trim($m[1]," ,"));
        return $street!==''?[$city,$street,$type,$number]:null;
    }
}
